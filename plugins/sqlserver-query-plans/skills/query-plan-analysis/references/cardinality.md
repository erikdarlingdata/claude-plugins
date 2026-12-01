# Estimates versus actuals

Most bad plans are good plans built on bad row counts. Diagnose the estimate
before you blame the optimizer.

## Always normalize per execution

Showplan reports these on different bases:

- `EstimateRows` — rows the optimizer expects **per execution** of the operator.
- `ActualRows` — rows actually emitted, **summed over every execution and every
  thread**.
- `ActualExecutions` — recorded **per thread**. What it adds up to depends on
  where the operator sits (below).

So the only valid comparison is:

```
actual per execution = ActualRows / executions
skew = (actual per execution) / EstimateRows
```

where `executions` is how many times the operator ran **as a whole**:

- **Serial**: the single thread's `ActualExecutions`.
- **Parallel, on the inner side of a nested loop** (no exchange between the
  operator and that join): each thread runs complete executions for the outer
  rows it holds, so **sum** `ActualExecutions` across threads.
- **Parallel, anywhere else**: the threads **share** each execution. A DOP 8 scan
  shows `ActualExecutions="1"` on eight threads and ran once, with its pages split
  between them; `EstimateRows` is for that one run. Use the **largest**
  per-thread value (1, or N when the whole branch is rebound N times under a
  serial nested loop). Summing here divides the actual rows by DOP and invents
  an overestimate: a scan that returned 5,829 rows against an estimate of 27,572
  is a 4.7x overestimate, not "729 per execution, 37.8x".

An index seek on the inner side of a nested loop that shows `EstimateRows="1"`
and `ActualRows="4000000"` over `ActualExecutions="4000000"` estimated
**perfectly**. Reporting a 4-million-times underestimate there is the single most
common way to be loudly wrong about a plan, and it is instantly recognizable to
anyone who knows plans.

`EstimateExecutions` (or `EstimateRebinds` + `EstimateRewinds` + 1, which is what
SSMS shows; plans from 2022 CU28 and 2025 CU11 have no EstimateExecutions) tells you what
the optimizer expected the execution count to be. The digest prints it, and flags
a Nested Loops whose inner side is estimated at executions far from the outer
side's rows times executions. It skips a gap of fewer than 100 executions, and
an outer side that probes a bitmap: there the outer EstimateRows is the count
before the bitmap, while the inner side is costed for the rows after it, so the
ratio looks wrong when the plan is fine. When the row estimate per
execution is right but the *execution count* is badly wrong, the problem is on
the outer side of the join, not at the operator you are looking at.

## The optimizer's default guesses

When statistics are missing or unusable, the optimizer stops estimating and starts
guessing: it applies a fixed selectivity to the table's cardinality instead of
reading a histogram.

**Do not memorize the fractions.** They differ between the default and legacy
cardinality estimators (`CardinalityEstimationModelVersion`), and they differ by
predicate type. Quoting a specific percentage as though it were universal is a
good way to be confidently wrong.

What matters is recognizing the shape. An estimate that is a suspiciously round
fraction of `TableCardinality` — a clean 30%, 10%, 9%, 1% — is almost always a
guess rather than a measurement. `scripts/extract.py` flags estimates that land on
one of these known fixed fractions, without claiming which guess it is.

The consequence is the same whichever fraction it landed on: the optimizer had
nothing to work with. The fix is to give it information, not to hint the query.

The default CE also combines predicates using *exponential backoff* rather than the
legacy CE's assumption that predicates are independent. Both are wrong when the
columns are correlated; they are wrong by different amounts.

## Common causes, in rough order of frequency

**Table variables.** A table variable has no column statistics, on any version,
**even when it is indexed**. Predicate selectivity against one is therefore always
a guess.

Its *cardinality* estimate depends on the version:

- Without table variable deferred compilation (before SQL Server 2019, or below
  compatibility level 150), the estimate is a fixed one row regardless of how many
  rows it holds.
- With deferred compilation (2019+, compat 150), the optimizer uses the table
  variable's real cardinality. But inside a **stored procedure**, that cardinality
  is sniffed at first compile and reused by every later execution of the cached
  plan — exactly like parameter sniffing. It is right for the call that compiled
  the plan and can be badly wrong for the ones that follow.

`OPTION (RECOMPILE)` on the referencing statement gives an accurate cardinality on
any version. It still does not give you column statistics.

A table variable feeding a nested loop join is the classic cause of a plan that
works on a laptop and dies in production. See `rewrites.md`.

**Implicit conversion on a predicate.** If the column's type must be converted to
match the literal or parameter, the optimizer cannot use the histogram and falls
back to a guess. See `warnings.md`.

**A function wrapping the column.** `WHERE YEAR(OrderDate) = 2024` is not
SARGable. The optimizer has no statistic on `YEAR(OrderDate)` and guesses. Rewrite
as a range: `WHERE OrderDate >= '2024-01-01' AND OrderDate < '2025-01-01'`.

**Stale statistics.** The histogram describes data that no longer exists. Check
whether the estimate matches what the table *used to* look like. Auto-update
triggers at roughly `SQRT(1000 * rowcount)` modifications for large tables, which
on a billion-row table is a million rows — a table can drift very far while
statistics still count as fresh.

**Correlated predicates.** `WHERE City = 'Chicago' AND State = 'IL'` — the
optimizer multiplies the two selectivities as if independent, and badly
underestimates. Multi-column statistics or a filtered index can help.

**Parameter sniffing.** The estimate is correct for the value the plan was
compiled with and wrong for the value it ran with. Check
`ParameterCompiledValue` against `ParameterRuntimeValue`. This is not a bad
estimate in the usual sense — the histogram was fine — so the fix is different.

**Local variables and `OPTIMIZE FOR UNKNOWN`.** A local variable's value is not
known at compile time, so the optimizer cannot use the histogram. For equality it
falls back on the density vector (average rows per distinct value); for a range
predicate, on a fixed guess. Either way the estimate is stable and often poor.
`OPTION (RECOMPILE)` lets the optimizer see the runtime value and use the
histogram instead. A parameter is sniffed and a local variable is not — see
`rewrites.md`, they are not interchangeable.

**Multi-statement table-valued functions.** Fixed estimate of 1 row before 2014,
100 rows from 2014 on, regardless of what the function returns. Interleaved
execution in 2017+ fixes this for the first execution. Inline TVFs do not have the
problem at all.

## Which direction matters

**Underestimate** — the optimizer thinks fewer rows than there are. It picks
nested loops, key lookups, serial plans, and too-small memory grants. The result
is spills, and joins that repeat millions of times. Underestimates usually
present as a query that is much slower than it should be.

**Overestimate** — the optimizer thinks more rows than there are. It picks hash
joins, sorts, parallelism, and enormous memory grants. The result is memory
pressure, `RESOURCE_SEMAPHORE` waits, and concurrency collapse across the
instance. Overestimates often present as one query that is fine alone and a
server that falls over under load.

An overestimate can also cause an eager index spool: the optimizer decides that
building a temporary index at runtime will pay for itself over the many rows it
expects, then builds it for a handful of rows. If you see one, look for a large
overestimate on the operator feeding it.

## What to do about it

In order of preference:

1. Fix the estimate. Update statistics, remove the implicit conversion, make the
   predicate SARGable, replace the table variable with a temp table.
2. Give the optimizer information it does not have. Multi-column statistics,
   filtered statistics, a filtered index.
3. Restructure the query so the bad estimate does not matter. Materializing an
   intermediate result into a `#temp` table gives the optimizer real statistics
   at the cost of a write.

   **Only a `#temp` table does this.** A CTE is not materialized — it is expanded
   into the outer query and re-executed once per reference, so it produces no
   intermediate result and no statistics. A table variable is materialized but
   carries no column statistics. Neither substitutes for a `#temp` table here.
   See `rewrites.md`.
4. Only then, hints. And when you use one, say what estimate it is compensating
   for.
