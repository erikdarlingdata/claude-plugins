# Query Store plan control

Read this in three cases. A statement already has a forced plan or a Query Store hint. You want to recommend one. A query got slow and you do not know why.

A force is a request to the optimizer, not a guarantee. Check what runs.

Plan forcing needs SQL Server 2016 or later. Query Store hints need SQL Server 2022 or later, Azure SQL Database or Azure SQL Managed Instance.

## Check for a force or a hint first

Before you tune a statement, check whether it already has a forced plan or a hint. Two fixes on one statement hide each other. A hint can change the plan that a force was built for, and a force can make a rewrite look like it did nothing.

```sql
SELECT p.query_id, p.plan_id, p.is_forced_plan, p.plan_forcing_type_desc,
       p.force_failure_count, p.last_force_failure_reason_desc
FROM sys.query_store_plan AS p
WHERE p.query_id = @query_id
AND   p.is_forced_plan = 1;

SELECT h.query_id, h.query_hint_text, h.query_hint_failure_count,
       h.last_query_hint_failure_reason_desc
FROM sys.query_store_query_hints AS h   -- SQL Server 2022 and later
WHERE h.query_id = @query_id;
```

On a sudden slowdown, look for a forced plan first. That includes a plan that automatic plan correction forced. `plan_forcing_type_desc` is `AUTO` for those and `MANUAL` for a person's force (SQL Server 2017 and later). See [sys.query_store_plan](https://learn.microsoft.com/en-us/sql/relational-databases/system-catalog-views/sys-query-store-plan-transact-sql).

## A forced plan is not proof that the plan runs

The documentation says that `is_forced_plan` "doesn't guarantee that this exact plan will be used", and that `force_failure_count` "can be incremented only when the query is recompiled". Forcing "typically produces exactly the same or a similar plan". Source: [sys.query_store_plan](https://learn.microsoft.com/en-us/sql/relational-databases/system-catalog-views/sys-query-store-plan-transact-sql).

So a plan that shows `is_forced_plan = 1` and `force_failure_count = 0` has not been proved to run. To check:

1. Read `force_failure_count` and `last_force_failure_reason_desc` for the plan.
2. Read new runtime stats for the query (`sys.query_store_runtime_stats` joined on `plan_id`) and see which `plan_id` the recent runs landed on.
3. Check again after a recompile, because the failure count goes up only on a recompile. A count of zero before the next recompile means that nothing is tested yet.

What a failed force looks like:

Measured on SQL Server 2025 with a made-up table and `QUERY_CAPTURE_MODE = ALL`. The plan was forced, then the index that it used was dropped. The first run after the drop recompiled. The plan kept `is_forced_plan = 1` and `force_failure_count` went to 1 with `NO_INDEX`. Every later run was recorded under a different `plan_id`, the plan that the optimizer chose instead. A second run that reused the cached plan did not raise the count again.

A report that shows only `is_forced_plan` says the force is healthy. The runtime stats show that it is not.

A healthy force can also record runs under a new `plan_id` with the same shape. Compare `query_plan_hash` and the operators of the new plan with the forced one before you call a force broken.

### Failure reasons to know

All come from `last_force_failure_reason_desc` in [sys.query_store_plan](https://learn.microsoft.com/en-us/sql/relational-databases/system-catalog-views/sys-query-store-plan-transact-sql).

- `NO_INDEX` (error 8712): the index that the plan uses no longer exists. Search plans for an index before you drop it.
- `OPTIMIZATION_REPLAY_FAILED` (error 8675): the optimizer cannot rebuild the plan from the forced one.
- `HINT_CONFLICT`: a hint on the statement conflicts with the forced plan.
- `SETOPT_CONFLICT`: a SET option conflicts with the forced plan.
- `TIME_OUT`: the optimizer ran out of time while it replayed the plan.

## A change to the statement gives a new query_id

`query_id` links to one `query_text_id` and one `context_settings_id` ([sys.query_store_query](https://learn.microsoft.com/en-us/sql/relational-databases/system-catalog-views/sys-query-store-query-transact-sql)). A force and a Query Store hint attach to a `query_id`. When a release changes the statement, the statement gets a new `query_id` and the force or the hint on the old one stops applying. We recommend that you look up the new `query_id` after each release and set the force or the hint again.

Measured on SQL Server 2025 (RTM-CU10): adding a second space or a trailing comment to a statement gave a new `query_id` and the same `query_hash`. Changing a literal from 5 to 6 gave a new `query_id` and the same `query_hash` too.

## An OPTION hint and query_hash

The documentation says that Query Store computes `query_hash` on the bound logical tree and that "Query hints aren't included as part of the hash". Measured on SQL Server 2025 (RTM-CU10) with `QUERY_CAPTURE_MODE = ALL`, the Query Store `query_hash` of the same statement changed when each of these was added. Each new hash matched the `query_hash` in `sys.dm_exec_query_stats`:

- `OPTION (MAXDOP 1)`
- `OPTION (MAXDOP 2)`
- `OPTION (RECOMPILE)`
- `OPTION (OPTIMIZE FOR UNKNOWN)`
- a table hint, `WITH (INDEX (ix))`

`query_plan_hash` stayed the same in all of them, because the plans had the same shape. So on that build the documentation and the behavior disagree. Do not rely on either. We recommend that you key an eviction job or an alert on `query_id`, `query_hash` and `query_plan_hash` together. Check the hash on your own version before you depend on it. Capture mode `AUTO` can hide a cheap statement, so use `ALL` on the copy for this check.

## Query Store hints

Source: [Query Store hints](https://learn.microsoft.com/en-us/sql/relational-databases/performance/query-store-hints).

- A Query Store hint attaches to one `query_id`. Query Store is a per-database store, so the hint applies in that database only.
- Set it with `sys.sp_query_store_set_hints` and clear it with `sys.sp_query_store_clear_hints`. The hint text has the form `N'OPTION (...)'`. A new call replaces the earlier hint text for that `query_id`.
- If a hint makes the query fail, the engine ignores the hint and the query still runs. The exception is `ABORT_QUERY_EXECUTION` (SQL Server 2025), which blocks the query on purpose. A statement that never runs can have that hint, so check for it. The failure shows only in `sys.query_store_query_hints` (`last_query_hint_failure_reason_desc`, `query_hint_failure_count`). Read it after you set a hint, because the call itself succeeds.
- Query Store hints are not supported for a statement that qualifies for simple parameterization.
- Query Store hints override a hard-coded statement hint and a plan guide.
- Microsoft ships a sample procedure that sets or clears hints for every `query_id` that has one `query_hash` (`sp_query_store_modify_hints_by_query_hash`, linked from the page above). Use it when one statement appears under many `query_id` values.
- On a readable secondary, a hint has no effect unless Query Store for secondary replicas is on. That is SQL Server 2025, in preview, and off by default.

## A statement that will not force: SELECT ... INTO

Some reports say that a `SELECT ... INTO #temp` statement fails forcing with `OPTIMIZATION_REPLAY_FAILED`. The documentation does not list `SELECT INTO` as a limit of plan forcing. A test on SQL Server 2025 (RTM-CU10) captured two plans for `SELECT ... INTO #t FROM <table> WHERE <column> = 7`, one with an index and one without. It forced the scan plan, cleared the procedure cache and ran the statement. 

The force took. `force_failure_count` stayed 0 and the runs were recorded under the forced `plan_id`. The failure did not reproduce, so do not tell anyone that `SELECT INTO` cannot be forced. When a force does fail on your statement, read `last_force_failure_reason_desc` and fix that reason. If the force cannot be fixed, a Query Store hint (for example a join hint) can often keep the shape. We recommend that you test that on the copy first.

## Leave a force or a hint in place after a code fix

We recommend that you leave a force or a hint in place after a code fix. It holds the good plan if you have to roll the code back. Remove it later, on purpose. Wait until the fix has run for a while and the runtime stats look right. A force that nobody remembers is the first thing to check at the next sudden slowdown.

## Stop-gap for one bad cached plan

If one cached plan is the problem and you need a stop-gap, evict only that plan. Do not clear the whole cache. Find the `plan_handle` in `sys.dm_exec_query_stats`, check that its `query_hash` and `query_plan_hash` are the ones that you mean, and run `DBCC FREEPROCCACHE (plan_handle)`. The documentation says that a `plan_handle` argument removes only that plan ([DBCC FREEPROCCACHE](https://learn.microsoft.com/en-us/sql/t-sql/database-console-commands/dbcc-freeproccache-transact-sql)). The next compile can build the same bad plan, so pair it with a durable fix. A force, a hint or a code change all qualify.

This is a production stop-gap that someone approves. It is not part of the tuning steps, which run on the copy.
