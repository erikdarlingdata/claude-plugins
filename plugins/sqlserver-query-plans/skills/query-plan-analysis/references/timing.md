# Where the time actually went

The numbers on a plan operator do not mean what they look like they mean. This
file is the one that keeps you from being confidently, precisely wrong.

## Cost is not time

`EstimatedTotalSubtreeCost`, `StatementSubTreeCost`, and SSMS's "Query cost
(relative to batch): 97%" are all derived from the optimizer's row estimates and
a fixed hardware model from the late 1990s. They are **estimates in every plan,
including actual plans**. Nothing recomputes them after execution.

Consequences:

- The highest-cost operator is frequently not the slow one.
- An operator can show 0% cost and consume the entire runtime. A scalar UDF is
  the classic case: pre-2019 the optimizer costs it at essentially nothing while
  it runs once per row.
- Two plans' cost numbers are only comparable if their estimates were equally
  good, which is exactly what you are trying to determine.

- SQL Server never shows an operator's subtree cost above the statement cost: it
  lowers a higher one to the statement cost. A node at the statement cost that
  costs more than its parent was capped, so its real cost is unknown and larger.
  The digest lists it apart instead of ranking it, and its parent's self cost
  (subtree minus child) is unknown too.

Use cost to understand *why the optimizer chose what it chose*. Never use it to
say what was slow.

## Row mode reports cumulative time; batch mode does not

Every `RelOp` in an actual plan carries `<RunTimeInformation>` with one
`<RunTimeCountersPerThread>` per thread. The attributes you care about:

| Attribute | Meaning | Aggregate across threads by |
|---|---|---|
| `ActualRows` | rows emitted | **sum** |
| `ActualRowsRead` | rows examined before the predicate | **sum** |
| `ActualExecutions` | times this thread started the operator | **sum** on a nested loop's inner side, **max** elsewhere in a parallel branch (threads share each execution; see `cardinality.md`) |
| `ActualCPUms` | CPU consumed | **sum** |
| `ActualElapsedms` | wall clock | **max** |
| `ActualLogicalReads` | pages read from buffer pool | **sum** |

Elapsed takes the max because threads run concurrently; the operator finished
when its slowest thread finished. CPU sums because every thread burned its own.

Now the trap. In **row mode**, `ActualElapsedms` and `ActualCPUms` are
**cumulative**: an operator's numbers include everything in its subtree. The
root node's elapsed time is therefore the whole query's elapsed time. Sorting
operators by raw `ActualElapsedms` sorts them by depth, and always crowns the
root. This is meaningless and it looks authoritative.

In **batch mode**, operators pipeline, and each reports its own standalone time.
No subtraction needed. Check `ActualExecutionMode` (falling back to
`EstimatedExecutionMode`) per operator — a single plan can mix both.

## Computing self time

For a row-mode operator:

```
self elapsed = ActualElapsedms - sum(effective elapsed of each child)
self CPU     = ActualCPUms     - sum(effective CPU of each child)
```

For a batch-mode operator, self time is the reported time. Do not subtract.

Three complications make "effective elapsed of each child" more than a lookup:

**Pass-through operators carry no runtime stats.** Compute Scalar is the usual
one. Its `ActualElapsedms` is absent or zero, not because it was instant but
because SQL Server does not record it. Subtracting zero for it makes its parent
absorb the whole subtree below. When a child has no runtime stats, look *through*
it and sum its children instead.

**Exchange operators lie.** `Parallelism` (Gather Streams, Repartition Streams,
Distribute Streams) accumulates time spent waiting on whatever is downstream. A
spilling sort above an exchange inflates the exchange's numbers. Worse, thread 0
of an exchange is the coordinator, and its elapsed time is the wall clock for the
entire parallel branch, not the operator's own work.

When computing an exchange's own time, ignore thread 0 and use the slowest worker
thread. When an exchange is a *child* of a serial parent (one thread) and you need
its contribution to that parent, take the max over its children rather than its
own reported number. A parent that runs on several threads takes the exchange's
own per-thread numbers instead, as below. Treat any self time you compute for an
exchange as advisory. Do not build a conclusion on it.

**Parallel plans must subtract within a thread, never across threads.** For each
thread *t*:

```
self[t] = parent_elapsed[t] - sum(child_elapsed[t])
self    = max over t of self[t]
```

CPU uses the same per-thread subtraction, then **adds** the threads instead of
taking the slowest one, because every thread burned its own:

```
self_cpu = sum over t of (parent_cpu[t] - sum(child_cpu[t]))
```

Subtracting an aggregate child total from an aggregate parent total mixes threads
that never ran together and produces garbage, frequently negative, which then
clamps to zero and hides the real hotspot.

**An exchange child is subtracted by its own threads, never the branch below it.**
Thread numbers restart in every branch, so thread 15 above a Repartition Streams
and thread 15 below it are different workers. The exchange's own entries are its
consumer side, under the parent's thread numbers, so for the parent's thread *t*
subtract the exchange's elapsed and CPU on thread *t*. They already include the
wait on the branch below, so nothing from that branch is subtracted as well. An
exchange with no per-thread counters subtracts nothing. At DOP 16, subtracting the
scan below a Repartition Streams from the Hash Match Aggregate above it gave 549 ms
of self elapsed and ranked the aggregate first. The exchange's own thread 14, the
worker that received 1,440,000 of the 2,000,000 rows, gives 199 ms (#89).

CPU always takes the exchange's own numbers: CPU does not accumulate while a
thread waits. **Elapsed has one exception, a parent that spilled.** Its tempdb time
lands in the exchange's own elapsed, so subtracting that would hand the spill to
the exchange: in one spill plan a Repartition Streams under a spilling Sort read
12.6 to 13.4 s per thread on 1.5 to 2.0 s of CPU, over a scan that took 1.0 to
1.3 s. For a parent with a spill warning, take the slowest thread below the
exchange off every thread instead (the per-thread form of "take the max over its
children" above).

`scripts/extract.py` implements all of this. Prefer it to doing the arithmetic
by hand.

## Batch-mode subtrees under a row-mode parent

If a row-mode operator sits above a contiguous batch-mode region, that region's
operators each reported standalone times. To subtract the region's contribution
from the row-mode parent, **sum** the batch operators' elapsed times across the
region, stopping at any `Parallelism` boundary. Do the same for CPU. Taking just
the topmost batch operator's time undercounts and inflates the parent's apparent
self time.

## Statement-level totals

`<QueryTimeStats>` on the `QueryPlan` element gives the authoritative totals:

- `ElapsedTime` — wall clock, milliseconds
- `CpuTime` — CPU, milliseconds
- `UdfElapsedTime` / `UdfCpuTime` — time inside scalar UDFs, when present

`UdfCpuTime` is worth checking whenever it exists. It is time the plan's
operators mostly do not attribute to themselves, and it is often the answer.

CPU far exceeding elapsed means parallelism, which is expected. Elapsed far
exceeding CPU means the query spent its life waiting — check `<WaitStats>`, and
`GrantWaitTime` in `<MemoryGrantInfo>`.

## Self times need not sum to the total in a parallel plan

In a **serial row-mode** plan, per-operator self elapsed times should roughly sum
to `QueryTimeStats/@ElapsedTime`. If they sum to several times the total, you
forgot to subtract children.

In a **parallel** plan they legitimately exceed it, sometimes substantially. Each
operator's elapsed is the max across its threads, and separate branches of the
plan run concurrently, so overlapping work is counted more than once. Two hot
operators showing 69.6s and 25.5s in a query that took 71.1s is not an arithmetic
error and does not mean you double-counted. Do not talk yourself out of a correct
answer because the numbers do not add up — in a parallel plan, they should not.

Self **CPU** behaves differently again: it sums across threads, so total CPU
routinely exceeds total elapsed by roughly the degree of parallelism. That is what
parallelism is.

## An operator with time but no CPU did not work

Self elapsed far exceeding self CPU on a single operator means it was **blocked**,
not busy. It burned wall clock waiting for something — a spilling child, an
exchange, a memory grant. Reporting it as "the hot operator" sends the reader after
the wrong thing. Find what it waited on. The digest flags these.

The reverse — self CPU exceeding self elapsed — just means the operator ran on
several threads, and is expected in a parallel plan.

## One version caveat

Row-mode cumulative timings are the default on every version. SQL Server 2022 adds
an undocumented, off-by-default trace flag (7418) that makes row-mode operators
report **exclusive** times, like batch mode. If a 2022 plan's numbers refuse to
reconcile — children summing to more than their parent — that flag is worth ruling
out before you assume the plan is lying.

## Sanity checks before you publish a number

- Is your top operator by self time the root node? Then you almost certainly
  computed cumulative time, not self time.
- Did you compute a negative self time and clamp it? That is a signal you
  subtracted across threads or through an exchange, not a signal the operator
  took zero time.
- Are you quoting a self elapsed time next to a *cumulative* CPU number? They are
  not comparable and the pairing is nonsense. Self elapsed and self CPU are both
  fine to quote, as long as you say which is which.
- Did you check `UdfCpuTime`? If it is large, the operators are lying to you by
  omission and the answer is the scalar UDF.
