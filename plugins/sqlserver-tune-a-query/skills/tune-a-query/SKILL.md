---
name: tune-a-query
description: Tune one slow SQL Server query or stored procedure from start to finish, with every test run on a copy of the database. Use when someone names a slow query, a query_id, a stored procedure, or a slow screen or report, and asks why it is slow or how to make it faster.
---

# Tune a query

Do the steps in order. Do not write a rewrite before step 4.

Steps 3 to 5 run queries. Run them on a copy of the database, never on production. The copy is a restored or cloned database on a server that no user depends on. If you do not know which server is the copy, ask before you run anything.

This skill is for queries that read data. If the slow statement changes data (`INSERT`, `UPDATE`, `DELETE` or `MERGE`), ask the user how to test it on the copy.

## 1. Find it

- Get the query text, its plans and its runtime history. Use the first source that you have:
  - The Performance Monitor MCP server (Lite or Darling): `get_top_queries_by_cpu`, `get_top_procedures_by_cpu`, `get_query_store_top` and `get_query_trend`. Tool names change between versions, so read the server's tool list first.
  - `sp_QuickieStore` for Query Store data, or `sp_QuickieCache` for the plan cache. Both are in Erik Darling's DarlingData repository.
  - The Query Store views: `sys.query_store_query`, `sys.query_store_plan` and `sys.query_store_runtime_stats`.
- Record how often it runs, how long it takes, and whether that changed recently.
- If it got slow on a specific day, look for what changed that day before you rewrite anything. Examples are a new plan, a deployment, a statistics update and a large data load. A query that got slow last Tuesday is a different problem from a query that was always slow.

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
- Compare the plan shape and the run time with production. If they do not match, stop and tell the user. Results from a repro that does not match production do not apply to production.

## 4. Write variants

- Write three to six variants. Each variant tests one idea: a rewrite, an index, or a hint that you can explain.
- Put the original first. Every variant is compared to the original.
- If the sqlserver-before-you-ship plugin is installed, use its cards for ideas. Read the trade-offs on a card before you use its idea.

## 5. Compare the variants

If `dbo.CompareQueryVariants` exists on the copy, use it. Put the variants in `#variants` (`variant_id`, `variant_name`, `variant_sql`, with the lowest `variant_id` for the original) and execute the procedure. Erik Darling's AI for Database Teams course includes it.

If the procedure does not exist, do the comparison yourself:

1. Read every variant before you run it. The comparison runs each variant as your login.
2. Create a temp table for the results. `sys.dm_exec_describe_first_result_set` gives the columns of the original query.
3. Run each variant once without timing it, and insert its results into the temp table. This run also loads the data into memory, so every timed run starts warm.
4. Compare the results of each variant with the results of the original. Use `EXCEPT` in both directions, and then compare a count of each distinct row, because `EXCEPT` ignores duplicate rows.
5. Run each variant at least three more times, and time each run. Insert the results into a temp table on every timed run, the original included. Then every variant pays the same cost for its results, and the client adds no time to display rows.
6. Record CPU time and elapsed time for each run. Read `cpu_time` from `sys.dm_exec_requests` for your own session before and after the run.

For the comparison:

- Compare CPU time and elapsed time. Do not rank variants by logical reads, because fewer reads do not always mean less time.
- For an index variant, create the index, run the comparison, and drop the index. Then try the next index. If two index variants exist at the same time, you cannot tell which one made the difference.
- Do not clear the buffer pool or the plan cache (`DBCC DROPCLEANBUFFERS`, `DBCC FREEPROCCACHE`) on a server that other people use.

## 6. Report

- Show the whole comparison table before you recommend anything.
- If the results of a variant do not match the original, find out why and say why. A fast wrong answer is still wrong. In the output of `dbo.CompareQueryVariants`, `NO` in `results_match` means that the results do not match.
- Recommend one variant and give the reason.
- Say what the recommendation needs on production: a code change, a new index, or a hint. For an index, say what it costs on writes and storage. Do not make the change on production.
- Read the plan of the winning variant and say where the remaining time goes. That is the next round.

## Stop and ask when

- You do not know which server is the copy.
- The repro does not match production.
- The best variant needs a change on production.
- Three rounds in a row did not make it faster.
