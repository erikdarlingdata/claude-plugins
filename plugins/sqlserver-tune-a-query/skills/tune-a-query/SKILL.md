---
name: tune-a-query
description: Tune one slow SQL Server query or stored procedure from start to finish, with every test run on a copy of the database. Use when someone names a slow query, a query_id, a stored procedure, or a slow screen or report, and asks why it is slow or how to make it faster.
---

# Tune a query

Do the steps in order. Do not write a rewrite before step 4.

Steps 3 to 5 run queries. Run them on a copy of the database, never on production. The copy is a restored or cloned database on a server that no user depends on. If you do not know which server is the copy, ask before you run anything.

Steps 1 and 2, and getting the repro script in step 3, only read. On production, run only the sources that those steps name. Do not install anything on production, and do not run the slow query there.

Steps 7 and 8 happen after someone ships the change. They only read production.

This skill is for queries that read data. If the slow statement changes data (`INSERT`, `UPDATE`, `DELETE` or `MERGE`), ask the user how to test it on the copy.

## 1. Find it

- Get the query text, its plans and its runtime history. Use the first source that you have:
  - The Performance Monitor MCP server (Lite or Darling): `get_top_queries_by_cpu`, `get_top_procedures_by_cpu`, `get_query_store_top` and `get_query_trend`. Tool names change between versions, so read the server's tool list first.
  - `sp_QuickieStore` for Query Store data, or `sp_QuickieCache` for the plan cache. Both are in Erik Darling's DarlingData repository.
  - The Query Store views: `sys.query_store_query`, `sys.query_store_plan` and `sys.query_store_runtime_stats`.
- Record how often it runs, how long it takes, and whether that changed recently.
- If it got slow on a specific day, look for what changed that day before you rewrite anything. Examples are a new plan, a deployment, a statistics update and a large data load. A query that got slow last Tuesday is a different problem from a query that was always slow.
- Read `references/sources.md` before you trust a number. It covers what each source cannot see, the time zones, and the check for a force or a hint on the statement.

## 2. Read the plan

- Read the plan with a plan tool. Do not read the plan XML yourself. Use the sqlserver-query-plans plugin, the Performance Studio MCP server, or `analyze_query_plan` on the Performance Monitor MCP server.
- Write down where the time goes: operator times, estimated rows against actual rows, spills and waits.
- Cost percentages are estimates. If you have actual operator times, ignore the cost percentages.
- A plan from the plan cache or Query Store has no actual row counts and no operator times. After step 3, get the actual plan from the copy and read it the same way.

## 3. Reproduce it on the copy

- Start from a repro script. If the MCP server has `get_query_repro_script`, use it. If not, use Copy Repro Script in Performance Monitor, or `sp_QueryReproBuilder` from DarlingData.
- These scripts fill in the compiled parameter values, which are the values that the plan was built for. The compiled values are often not the values that make the query slow. Find the slow values before you call the query reproduced. If no source shows the slow values, ask the user.
- On the copy, run the compiled values first, so that you get the production plan. Then run the slow values.
- Use `sp_executesql` with parameters. Do not use local variables, because SQL Server cannot see the value of a local variable when it builds the plan.
- Run with the `SET` options of the application. Read them from the cached plan of the application, not from your own session. ODBC `sqlcmd` sets `QUOTED_IDENTIFIER OFF` by default ([docs](https://learn.microsoft.com/en-us/sql/tools/sqlcmd/sqlcmd-utility)), so run it with `-I`. The Go `sqlcmd` defaults to ON. A filtered index needs `QUOTED_IDENTIFIER ON` and the other options in [the table in CREATE INDEX](https://learn.microsoft.com/en-us/sql/t-sql/statements/create-index-transact-sql#required-set-options-for-filtered-indexes), and so does an indexed computed column. Without them the optimizer does not use the index, and a hint that names a filtered index fails. On SQL Server 2025 that failure was error 1934. A repro with the wrong options builds a different plan from production, and it can look like a plan problem that is not one.
- Compare the plan shape and the run time with production. If the plan shape is different, check the causes below. If it is still different, or the run time is not roughly the same, stop and tell the user. Results from a repro that does not match production do not apply to production.
- If the copy builds a different plan from production:
  - Check the `SET` options first (above).
  - Check the statistics. The plan XML records when each statistic was last updated (`LastUpdate` on `StatisticsInfo`, inside `OptimizerStatsUsage`). Compare those times with the time that production compiled its plan. A plan built just before a statistics update differs from a plan built just after it, and no deployment is involved. Do this before you blame a deployment.
  - Put the plan of production on the copy. Take the plan XML from Query Store or the plan cache and run the query with `OPTION (USE PLAN N'<plan xml>')`. The documentation says the result is "the same or similar" plan ([query hints](https://learn.microsoft.com/en-us/sql/t-sql/queries/hints-transact-sql-query)), so read the actual plan and check its shape. Do not assume it. The hint can fail. In one test on SQL Server 2025, a plan that seeks an index failed with error 8712 on a copy without that index. The query did not fall back to another plan. Create what the plan needs on the copy, or stop. A forced plan hides the plan that the copy picks on its own. Say in the report that the measurements use a plan from production.

## 4. Write variants

- Write three to six variants. Each variant tests one idea: a rewrite, an index, or a hint that you can explain.
- Put the original first. Every variant is compared to the original.
- Before you build a fix, count how many real calls take the code path that the fix changes. An early return saves time only on the calls that return early. Take the count from how production calls the code, not from your repro.
- Confirm the cause in the code before you apply a known fix pattern. Many compiles per call can come from dynamic SQL that builds a new text on each call. They can also come from temp table recompiles. Each needs a different fix. Count the compiles and recompiles first, with `sp_HumanEvents` (`@event_type = 'compiles'` and `'recompiles'`) from DarlingData. Its recompile output has the cause of each recompile.
- If the sqlserver-before-you-ship plugin is installed, use its cards for ideas. Read the trade-offs on a card before you use its idea.

## 5. Compare the variants

Use `sp_CompareQueryVariants` from Erik Darling's DarlingData repository (https://github.com/erikdarlingdata/DarlingData). It installs into `master`, and it runs the variants in the database that you call it from. Call it as `dbo.sp_CompareQueryVariants` from the database that the queries belong to. A call as `master.dbo.sp_CompareQueryVariants` runs every variant in `master`, so a variant that reads `DB_NAME()` or system views compares the wrong database. If you pass `@result_columns`, every column must allow NULL.

If it is not on the server of the copy, install it there if you have permission. Install the file `sp_CompareQueryVariants/sp_CompareQueryVariants.sql` from the DarlingData repository. Until the procedure is in a monthly release, the file is on the `dev` branch. The `DarlingData.sql` file in the `dev-latest` pre-release also installs it, together with every other DarlingData procedure. The copy is a server that no user depends on, so this does not break the rule about installing on production.

Put the variants in `#variants` (`variant_id`, `variant_name`, `variant_sql`). The lowest `variant_id` is the original. Every `variant_id` must be unique and not NULL.

Then run `EXECUTE dbo.sp_CompareQueryVariants`. Set `@runs` for the number of timed runs. The default is 3. The procedure refuses to run inside an open transaction.

If you cannot install the procedure, do the comparison yourself. Run the whole comparison as one script on one connection. A temp table is gone when its connection closes.

1. Read every variant before you run it. The comparison runs each variant as your login.
2. Create two temp tables with the columns of the original query. One holds the results of the original, and one holds the results of the variant under test. `sys.dm_exec_describe_first_result_set` gives the columns. It cannot describe a query that uses a temp table. In that case, write the column list yourself.
3. Run each variant once without timing it. Insert its results with `INSERT ... EXECUTE`, so that the text of the variant runs unchanged. Empty the table of the variant before each run. This run also loads the data into memory, so every timed run starts warm. `INSERT ... EXECUTE` is one statement, so one transaction stays open in tempdb until the variant finishes. An active transaction prevents log truncation, and a long one can fill the tempdb log ([docs](https://learn.microsoft.com/en-us/sql/relational-databases/logs/the-transaction-log-sql-server#factors-that-can-delay-log-truncation)). On a shared server, keep the runs short, and read `log_reuse_wait_desc` for `tempdb` in `sys.databases` during a long one. A readable secondary does not accept writes to its user databases, but it accepts writes to tempdb ([docs](https://learn.microsoft.com/en-us/sql/database-engine/availability-groups/windows/active-secondaries-readable-secondary-replicas-always-on-availability-groups)). If the copy is one, the capture tables must be temp tables.
4. Compare the results of each variant with the results of the original. Use `EXCEPT` in both directions, and then compare a count of each distinct row, because `EXCEPT` ignores duplicate rows. Compare string columns with a binary collation (`COLLATE Latin1_General_100_BIN2`), and compare their `DATALENGTH`. A temp table usually ignores case, and `=` ignores trailing spaces.
5. Run each variant at least three more times, and time each run. Insert the results into a temp table on every timed run, the original included. Then every variant pays the same cost for its results, and the client adds no time to display rows. Alternate the order of the variants from round to round (A B C, then C B A). Then no variant always runs last. Report the median and the spread (lowest and highest), not one run. Report compile time apart from execution time. A variant that compiles on every run is slow for a different reason than one that executes slowly. On a shared server, run the timed runs one at a time, never alongside another test.
6. Record CPU time and elapsed time for each run. Read `cpu_time` from `sys.dm_exec_requests` for your own session before and after the run. Read `SYSDATETIME()` at the same two points. Put both readings and the run in one batch. `cpu_time` counts the current request, so a reading in another batch starts from zero.

For the comparison:

- Give every variant, the original included, the same start. Before the comparison, run each one once with the compiled values, through `sp_executesql` with the same text that the comparison runs. Then compare with the slow values. `sp_executesql` reuses the plan for the same text with other values, so every plan is built for the compiled values, as on production. Do this run in the same way as the comparison: the same client, the same database, and the same text for each variant. Change only the values. SQL Server reuses a plan only for the same text and the same `SET` options. With `sp_CompareQueryVariants`, write each `variant_sql` as an `sp_executesql` call with the values in it. Execute the procedure once with the compiled values and `@runs = 1`, and then again with the slow values. If you skip this, the original keeps the plan from step 3 and each variant builds a new plan for the slow values. Then every variant looks faster, even a variant that changes only white space.
- The same start covers one compile order, the plan built for the compiled values. A plan built for the slow values first can be a different plan, and production can compile in either order. Test each fix under both orders. Also run each fix on big, medium, small and empty inputs, because one input can change the plan that every later call reuses.
- An index change makes SQL Server build new plans for that table. After you create or drop an index, run every variant once with the compiled values again before you time anything.
- To check the first run, read the cached plan of each variant on the copy after the comparison. Its compiled values must be the compiled values from step 3.
- Compare CPU time and elapsed time. Do not rank variants by logical reads, because fewer reads do not always mean less time.
- For an index variant, create the index, run the comparison, and drop the index. Then try the next index. If two index variants exist at the same time, you cannot tell which one made the difference.
- Do not clear the buffer pool or the plan cache (`DBCC DROPCLEANBUFFERS`, `DBCC FREEPROCCACHE`) on a server that other people or other agents use.
- The comparison ignores row order. If the original has an `ORDER BY`, check that each variant keeps it.
- The insert converts the columns of each variant to the types of the original, so 1.5 becomes 1 in an integer column. Compare the column types of each variant with the types of the original (`sys.dm_exec_describe_first_result_set`). Treat a type difference as a difference.
- `datetimeoffset` compares in UTC, so the same moment with another offset matches. Also compare `DATEPART(TZOFFSET, ...)`.
- `binary` and `varbinary` ignore trailing zero bytes. Also compare `DATALENGTH`.
- Give the string columns of the capture tables the collation of the original column (`collation_name` from `sys.dm_exec_describe_first_result_set`). With the collation of tempdb, `varchar` text from another code page loses characters.
- Use inputs that return rows and that reach every branch of the code. Two empty results always match. Run the parity check on the merged code that ships, not on the pieces.
- Do not use `CHECKSUM_AGG` or `BINARY_CHECKSUM` as a parity check. `CHECKSUM_AGG` "does not depend on the order of the rows" and can miss a change in the data ([docs](https://learn.microsoft.com/en-us/sql/t-sql/functions/checksum-agg-transact-sql)). A `BINARY_CHECKSUM` change "isn't guaranteed", and the documentation says to consider `HASHBYTES` ([docs](https://learn.microsoft.com/en-us/sql/t-sql/functions/binary-checksum-transact-sql)). On SQL Server 2025, `CHECKSUM_AGG` returned 0 for the values (5), (5) and 0 for (7), (7), so a pair of duplicate rows cancels out. It also returned the same value for (1), (2) as for (1), (2), (5), (5). Use `EXCEPT` and the count of each distinct row, as above.
- Check the comparison itself before you trust a match. Run it on a copy of the results of the original. First remove one row, then add one duplicate row, then change one value. All three must show as different.
- A `TOP` with an `ORDER BY` that has ties can return different rows on each run. Then a correct variant does not match. If a variant does not match, check whether the rows that differ are tied in the `ORDER BY`.
- A variant that creates a temp table builds new plans on every run for the statements that use the table. Say so in the report, because part of its gain can be the new plan.

## 6. Report

- Show the whole comparison table before you recommend anything.
- If the results of a variant do not match the original, find out why and say why. A fast wrong answer is still wrong. In the output of `sp_CompareQueryVariants`, read `results_match`:
  - `yes` means that the results and their types match the original.
  - `NO` means that the values differ.
  - `types differ` means that the values match after conversion, but a column type differs. `type_differences` names the column. Treat it as a difference to explain, not as a match.
  - `error` means that the variant failed. `error_message` says why.
  - `untrusted` means that the check on the comparison failed (`control_caught` is `NO`). Trust no match from that run.
- If `control_caught` is `could not run`, the original returned no rows or only NULL values, so the procedure did not check its comparison. Check the row count and the results of each variant yourself.
- If `types_match` is `not checked`, the procedure cannot describe the variant. Its match comes from the values only, so compare its column types yourself.
- Recommend one variant and give the reason.
- Say what the recommendation needs on production: a code change, a new index, or a hint. For an index, say what it costs on writes and storage. Do not make the change on production.
- If the recommendation is a forced plan or a Query Store hint, or the statement already has one, read `references/query-store-plan-control.md` first.
- Read the plan of the winning variant and say where the remaining time goes. That is the next round.

## 7. Verify on production

This step does not depend on the database engine, so another skill can link it. Do it after the change is released. It only reads. A result on the copy is a prediction, and this step checks it.

- Judge the change by total cost, not by the change per call. Total cost is the number of calls times the change per call. A large percentage on a rare query can be noise. A tiny change per call on a hot query can be a real amount of CPU. Report both numbers.
- Use a baseline of a normal week. State its dates, and match the weekdays and the hours of the day. Use at least one full day. Use several days for a query that runs in a few milliseconds. Skip holiday weeks, incident weeks and bulk-load weeks. A short window can show harm but cannot prove a saving.
- Use controls. Compare a changed database with an untouched database or host in the same window, and compare it with its own earlier window. A neighbor database is a control for server load. It is not a matched pair, because its data and its queries differ.
- Zero is not a pass. Before you trust a read that came back empty, prove that the read can return rows. Look up the query as released. The new version can have a new id, so search by its text or its hash, not only by the old id. Check the database and the hours. Run the read over a window where the event is known to occur.
- Prove that the change is live where you measure: the build that is running, and the switch that turns it on. A green deployment job is not proof.
- Change one thing at a time in each database. If the fix has a known price, such as more writes or more storage, state it in the report. Then a reviewer does not read the price as harm.

On SQL Server, `sp_QuickieStore` from DarlingData reads Query Store for this step:

- Regression mode compares two windows. Give the baseline in `@regression_baseline_start_date` and `@regression_baseline_end_date`, and the window after the release in `@start_date` and `@end_date`. Use `@regression_direction = 'regressed'` to list the queries that got worse, and `@regression_comparator = 'absolute'` for the absolute change. Set `@sort_order` to a total such as `'total cpu'` to rank by total cost. The comparison covers only query hashes that exist in both windows, so a query that has a new hash after the release does not appear. Look it up by its text with `@query_text_search`.
- `@include_query_hash_totals = 1` adds the total resource use of each query hash in the window.
- For a plan that flipped, `@sort_order = 'plan count by hashes'` ranks query hashes by how many plan shapes they have, and `plan_count_reasons` says why. It cannot be combined with regression mode, so run it on its own. `@find_parameter_sensitive = 1` finds plan shapes with wide swings, and `@only_queries_with_forced_plans = 1` and `@only_queries_with_forced_plan_failures = 1` list forced plans and their failures.
- `sp_HumanEvents` counts compiles and recompiles, which Query Store does not show.

## 8. Roll out and roll back

Write this before the first release step. Put it in the report from step 6.

- Write the rollback trigger and the undo command before the first step. The trigger is a measured condition from step 7 and a window, such as total CPU above the baseline for a stated period.
- Ship the change behind a switch that is off by default. Widen it in steps, for example one database, then a few, then all. Take a readout from step 7 at each step before you take the next one.
- Before you remove a switch, check that the old code does not default to the slow path. A host that still runs the old build, or a rollback, reads the switch that you removed.
- A fixed lock order removes a deadlock only when every writer uses it. Find every writer, including jobs and other applications, before you say that the deadlock is gone.

## Stop and ask when

- You do not know which server is the copy.
- You have no source for step 1, no plan tool for step 2, or no repro script for step 3.
- The repro does not match production.
- The best variant needs a change on production.
- Three rounds in a row did not make it faster.
- A rollback trigger from step 8 fires. Tell the user. Do not run the undo command on production yourself.
