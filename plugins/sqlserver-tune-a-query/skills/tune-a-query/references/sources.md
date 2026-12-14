# Know your source

Read this in step 1, before you trust a number from a source. Each source answers a different question and each one can be wrong in its own way. Say which source a number came from, and what that source cannot see.

## Plan cache snapshots are a minimum

`sys.dm_exec_query_stats` holds one row per cached query plan. The documentation says: "When a plan is removed from the cache, the corresponding rows are eliminated from this view." ([sys.dm_exec_query_stats](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-query-stats-transact-sql).)

So a total that you build from periodic snapshots of this view is a minimum. A plan that compiles, runs and leaves the cache between two snapshots is never seen. A statement that runs once, and a plan that memory pressure evicts, can be missing from every snapshot. Query Store keeps runtime stats after a plan leaves the cache, so use it to check a total from the plan cache. Query Store has its own limits, which are in the sections below.

The counters in the view start at `creation_time` of the plan, not at server start. Compare `creation_time` before you compare two plans.

## Time zones

The plan cache and Query Store use different clocks.

- The plan cache columns `creation_time` and `last_execution_time` are in server local time. The documentation says they are "recorded in the current timezone" ([sys.dm_exec_query_stats](https://learn.microsoft.com/en-us/sql/relational-databases/system-dynamic-management-objects/sys-dm-exec-query-stats-transact-sql)).
- The Query Store time columns, such as `last_execution_time`, are `datetimeoffset` ([sys.query_store_plan](https://learn.microsoft.com/en-us/sql/relational-databases/system-catalog-views/sys-query-store-plan-transact-sql)).

Measured on SQL Server 2025 (RTM-CU10) on a server at offset -08:00. `last_execution_time` in `sys.dm_exec_query_stats` matched `SYSDATETIME()` (09:18) and not `SYSUTCDATETIME()` (17:18). The Query Store rows for the same queries carried the offset `+00:00`. The procedure stats view, `sys.dm_exec_procedure_stats`, is also server local time by inference. That was not measured here.

Convert every source to UTC before you join two sources or build an hour in a report. For a `datetime` from the plan cache, use `SYSUTCDATETIME()` and `SYSDATETIME()` to find the server's offset right now. Near a daylight saving change that offset is wrong for older rows. Convert those with `AT TIME ZONE` and the server's zone name.

## Query Store does not see a readable secondary

Query Store has no record of the queries that run on a readable secondary replica on SQL Server 2016 to 2022. On SQL Server 2022 the feature needs trace flag 12606 and is not supported in production. On SQL Server 2025 it exists in preview and is off by default. Sources: [Query Store for secondary replicas](https://learn.microsoft.com/en-us/sql/relational-databases/performance/query-store-for-secondary-replicas).

An empty Query Store for a workload that you know runs on a secondary is not evidence that the workload is small. Use the plan cache and the wait stats on the secondary itself, and say so in the report. A Query Store hint has no effect on a secondary for the same reason. See `query-store-plan-control.md`.

## Each database compiles its own plan

The plan cache is per instance, but a plan belongs to the database that the statement ran in. The same code, deployed to many databases, compiles one plan for each of them, and each plan sees that database's statistics and data. A deploy can therefore make the plan good in some databases and bad in others.

After a deploy, count the databases for each `query_plan_hash` and compare CPU per run by plan. If two plans share the same code, the difference is in the data or the statistics, not in the code. This follows from how the plan cache works. It is a method, not a measured result. Do not average CPU across databases, because one skewed database can hide the rest.

## Joining Query Store views on a busy database

We recommend that you copy a filtered slice of each Query Store view into a temp table before you join them on a busy database. Filter on time and on the query or plan that you care about first, then join the temp tables. The reason is that one read of each view is steady, and the temp tables give the optimizer real row counts for the join. A join across the Query Store views on a database that is writing to them can read the same large view many times. This was not measured on a large Query Store, so it is a recommendation and not a measured gain. Time the join on the copy of a database with a big Query Store before you say how much it helps.

## Searching captured text

When you search captured query text with `LIKE`:

- Escape `_` and `[` in the pattern. `_` matches any one character, and `[` starts a character set. Use `ESCAPE` or wrap the character in brackets.
- Exclude your own query. The search text is in the text that you are searching, so your query finds itself. Filter on the text, for example `query_sql_text NOT LIKE N'%query_store%'`, or on your own `session_id` or `query_hash`.
- Test the predicate on a known positive and a known negative before you read the result. A search that returns nothing proves nothing until the same predicate finds a statement that you know is there.

## Application traces are samples

An application trace or an APM tool often samples. Do not count calls from a sample. Count calls with a server counter, such as `execution_count` in Query Store or `sys.dm_exec_procedure_stats`. Use the trace for the path through the application.

## Check for a force or a hint first

Before you tune a statement, check whether it already has a forced plan or a Query Store hint. Read `query-store-plan-control.md` for the queries. A force or a hint on the statement changes what every test in steps 3 to 5 measures.
