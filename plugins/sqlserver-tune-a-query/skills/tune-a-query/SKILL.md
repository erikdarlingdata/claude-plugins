---
name: tune-a-query
description: Tune one slow SQL Server query or stored procedure from start to finish, with every test run on a copy of the database. Use when someone names a slow query, a query_id, a stored procedure, or a slow screen or report, and asks why it is slow or how to make it faster.
---

# Tune a query

Do the steps in order. Do not write a rewrite before step 4.

Steps 3 to 5 run queries. Run them on a copy of the database, never on production. The copy is a restored or cloned database on a server that no user depends on. If you do not know which server is the copy, ask before you run anything.

Steps 1 and 2, and getting the repro script in step 3, only read. On production, run only the sources that those steps name. Do not install anything on production, and do not run the slow query there.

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
- Compare the plan shape and the run time with production. If the plan shape is different, or the run time is not roughly the same, stop and tell the user. Results from a repro that does not match production do not apply to production.

## 4. Write variants

- Write three to six variants. Each variant tests one idea: a rewrite, an index, or a hint that you can explain.
- Put the original first. Every variant is compared to the original.
- If the sqlserver-before-you-ship plugin is installed, use its cards for ideas. Read the trade-offs on a card before you use its idea.

## 5. Compare the variants

Use `sp_CompareQueryVariants` from Erik Darling's DarlingData repository (https://github.com/erikdarlingdata/DarlingData). It installs into `master`, and it runs the variants in the database that you call it from.

If it is not on the server of the copy, install it there if you have permission. Install the file `sp_CompareQueryVariants/sp_CompareQueryVariants.sql` from the DarlingData repository. Until the procedure is in a monthly release, the file is on the `dev` branch. The `DarlingData.sql` file in the `dev-latest` pre-release also installs it, together with every other DarlingData procedure. The copy is a server that no user depends on, so this does not break the rule about installing on production.

Put the variants in `#variants` (`variant_id`, `variant_name`, `variant_sql`). The lowest `variant_id` is the original. Every `variant_id` must be unique and not NULL.

Then run `EXECUTE dbo.sp_CompareQueryVariants`. Set `@runs` for the number of timed runs. The default is 3. The procedure refuses to run inside an open transaction.

If you cannot install the procedure, do the comparison yourself. Run the whole comparison as one script on one connection. A temp table is gone when its connection closes.

1. Read every variant before you run it. The comparison runs each variant as your login.
2. Create two temp tables with the columns of the original query. One holds the results of the original, and one holds the results of the variant under test. `sys.dm_exec_describe_first_result_set` gives the columns. It cannot describe a query that uses a temp table. In that case, write the column list yourself.
3. Run each variant once without timing it. Insert its results with `INSERT ... EXECUTE`, so that the text of the variant runs unchanged. Empty the table of the variant before each run. This run also loads the data into memory, so every timed run starts warm.
4. Compare the results of each variant with the results of the original. Use `EXCEPT` in both directions, and then compare a count of each distinct row, because `EXCEPT` ignores duplicate rows. Compare string columns with a binary collation (`COLLATE Latin1_General_100_BIN2`), and compare their `DATALENGTH`. A temp table usually ignores case, and `=` ignores trailing spaces.
5. Run each variant at least three more times, and time each run. Insert the results into a temp table on every timed run, the original included. Then every variant pays the same cost for its results, and the client adds no time to display rows.
6. Record CPU time and elapsed time for each run. Read `cpu_time` from `sys.dm_exec_requests` for your own session before and after the run. Read `SYSDATETIME()` at the same two points. Put both readings and the run in one batch. `cpu_time` counts the current request, so a reading in another batch starts from zero.

For the comparison:

- Give every variant, the original included, the same start. Before the comparison, run each one once with the compiled values, through `sp_executesql` with the same text that the comparison runs. Then compare with the slow values. `sp_executesql` reuses the plan for the same text with other values, so every plan is built for the compiled values, as on production. Do this run in the same way as the comparison: the same client, the same database, and the same text for each variant. Change only the values. SQL Server reuses a plan only for the same text and the same `SET` options. With `sp_CompareQueryVariants`, write each `variant_sql` as an `sp_executesql` call with the values in it. Execute the procedure once with the compiled values and `@runs = 1`, and then again with the slow values. If you skip this, the original keeps the plan from step 3 and each variant builds a new plan for the slow values. Then every variant looks faster, even a variant that changes only white space.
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

## Stop and ask when

- You do not know which server is the copy.
- You have no source for step 1, no plan tool for step 2, or no repro script for step 3.
- The repro does not match production.
- The best variant needs a change on production.
- Three rounds in a row did not make it faster.
