---
name: postgres-tune-a-query
description: Tune one slow PostgreSQL query or function from start to finish, with every test run on a copy of the database. Use when someone names a slow query, a queryid, a function, or a slow screen or report on PostgreSQL, and asks why it is slow or how to make it faster.
---

# Tune a query

Do the steps in order. Do not write a rewrite before step 4.

Steps 3 to 5 run queries. Run them on a copy of the database, never on production. The copy is a restored backup or a dump restored into a database on a server that no user depends on. If you do not know which server is the copy, ask before you run anything.

Steps 1 and 2 only read. On production, run only the sources that those steps name. Do not install or enable anything on production, and do not run the slow query there. Do not call `pg_stat_statements_reset()` there, because it throws away everyone else's history.

This skill is for queries that read data. `EXPLAIN (ANALYZE)` runs `INSERT`, `UPDATE`, `DELETE` and `MERGE` for real. If the slow statement changes data, ask the user how to test it on the copy.

The cards named below are in the `postgres-before-you-ship` plugin in this marketplace. Read a card's trade-offs before you use its idea.

## 1. Find it

- Get the query text, its runtime history and, if you can, its plan. Use the first source that you have:
  - The Performance Monitor MCP server (Darling): its `get_pg_*` reads. Tool names change between versions, so read the server's tool list first.
  - `pg_stat_statements`. See [Know how it runs today](https://github.com/erikdarlingdata/claude-plugins/blob/main/plugins/postgres-before-you-ship/skills/postgres-before-you-ship/cards/know-how-it-runs-today.md). The numbers are totals since the entry was created, so a mean covers last month and this morning alike. It counts only runs that finish, so a run cancelled by `statement_timeout` is not in it.
  - The server log, for errors, timeouts and slow statements that `pg_stat_statements` does not count.
  - `pg_stat_activity`, for what is running now.
- Rank by change, not by total. Read the view twice, with the time of each read, and subtract. Save both reads outside production, in a file or in your monitoring store. These columns subtract: `calls`, `total_exec_time`, `rows`, the `shared_blks_*` and `temp_blks_*` counters, and `wal_bytes`. Work out the mean for the window as the change in `total_exec_time` divided by the change in `calls`.
- Never compare windows by `max_exec_time`, `min_exec_time` or `stddev_exec_time`. They cover the life of the entry since its last reset, so they do not subtract. The documentation says `min_exec_time` and `max_exec_time` are zero until the statement runs for the first time after a reset. In PostgreSQL 17 and later, `minmax_stats_since` says when they started, and `pg_stat_statements_reset(0, 0, 0, true)` resets only them. See the [PostgreSQL 17 documentation](https://www.postgresql.org/docs/17/pgstatstatements.html) and the [current documentation](https://www.postgresql.org/docs/current/pgstatstatements.html).
- Throw out a row when its `stats_since` changed or a counter went down between the two reads. The entry was reset, or it was dropped and created again. `pg_stat_statements_info.dealloc` counts the entries dropped because more distinct statements than `pg_stat_statements.max` were seen.
- Entries are keyed by `queryid`, user and database. The PostgreSQL 17 documentation says two apparently identical queries are distinct if they use a table that was dropped and recreated between them. The current documentation says they "may be considered the same". On 18.7, a query stayed one entry with two calls across a `DROP TABLE` and `CREATE TABLE` of the same name, although the OID changed. 18.7 is the only version tested. On 17 and older, follow a statement across a rebuild by its normalized text, not by `queryid`.
- A value typed into psql and a parameter from the app are different entries. Find the entry the app uses, because its plan can differ from yours.
- Record how often it runs, how long it takes, and whether that changed recently.
- If it got slow on a specific day, look for what changed that day before you rewrite anything. Examples are a deployment, an autovacuum or autoanalyze of its tables (`last_autoanalyze` in `pg_stat_user_tables`), a large data load, a settings change and a version upgrade. PostgreSQL keeps no plan history, so you cannot see an old plan unless `auto_explain` logged it. A query that got slow last Tuesday is a different problem from a query that was always slow.

## 2. Read the plan

- Get the plan with `EXPLAIN (ANALYZE, BUFFERS, SETTINGS)`, on the copy after step 3. On production, only read a plan that `auto_explain` already logged. See [Look before you touch](https://github.com/erikdarlingdata/claude-plugins/blob/main/plugins/postgres-before-you-ship/skills/postgres-before-you-ship/cards/look-before-you-touch.md). If the `postgres-query-plans` plugin is installed, use it to read the plan.
- Write down where the time goes. Look at the actual time of each node, estimated rows against actual rows, `Rows Removed by Filter`, buffers, and sorts or hashes that went to disk.
- Actual rows and actual time are averages per loop, the same basis as the estimate, so compare them with the estimate directly. Multiply by `loops` only for the node's total rows and total time. An estimate of 1 against an actual of 1 with `loops=1000` is a correct estimate. Node times include the time of their children.
- Costs are unitless estimates and `EXPLAIN` never recalculates them after the run. When the plan has actual times, ignore the costs.
- A node's timing costs time. If two plans differ by a small amount, confirm it with `TIMING OFF`. The total execution time is still measured.
- Plain `EXPLAIN` and a plan from a different set of values are not the plan the app got. After step 3, get the plan for the app's values.
- Before you tune the plan, check that the plan is where the time went. `total_exec_time` in `pg_stat_statements` includes the time the server spends sending rows to the client, but `EXPLAIN (ANALYZE)` sends no rows. On 18.7, a query that returned 1.5 million rows (about 180 MB) took 972 ms in `total_exec_time` when the client read at once. It took 9,000 ms when the client waited 8 seconds before it read. `pg_stat_activity` showed the wait event `ClientWrite` in four of five samples. If the recorded time is far above the `EXPLAIN` time for the same values, sample `pg_stat_activity.wait_event` while the statement runs. If it is `ClientWrite`, the time is the client reading or the network. The fix is fewer rows or columns, or a faster reader, not a plan change. Repeat the check on your version, because this was measured on one version.
- If the time is waiting on locks, read the lock waits before you read the plan. An empty lock wait or deadlock read means nothing until you know the source can return rows. Check `SHOW log_lock_waits`, because the default is off on 18.7 (checked) and the current documentation shows it on. The other versions were not checked. Check `pg_stat_database.deadlocks` for deadlocks. A wait is logged only when it lasts longer than `deadlock_timeout`.
- To count lock waits from the log, count one of the two lines, not both. On 18.7, a wait that ended in a granted lock logged `still waiting for ShareLock ... after 211 ms` and later `acquired ShareLock ... after 1612 ms`. A wait that ended in a `lock_timeout` error logged only `still waiting`. So count `still waiting` for the number of waits, and read `acquired` for how long the waits that succeeded lasted.

## 3. Reproduce it on the copy

- Use the same major version and the same settings as production. `EXPLAIN (SETTINGS)` lists the planner settings that differ from the built-in defaults.
- Check the statistics. Compare `n_mod_since_analyze`, `last_analyze` and `last_autoanalyze` in `pg_stat_user_tables` for each table in the query, on production and on the copy. A restored copy has no planner statistics until `ANALYZE` runs. A copy with different statistics gets a different plan. PostgreSQL 18 and later can dump statistics with `pg_dump`, but the planner scales row estimates to the size of the table on disk.
- Run as the role that runs the query in production. Log in as that role, because `SET ROLE` does not apply the settings from `ALTER ROLE ... SET`. Those apply only at login. `work_mem` and `temp_file_limit` can differ per role (see `pg_db_role_setting`). `work_mem` is the limit for each sort or hash in the plan, and each parallel worker gets its own. `temp_file_limit` is a limit for each process. See the [resource settings documentation](https://www.postgresql.org/docs/current/runtime-config-resource.html).
- Use the parameter values the app sends, through `PREPARE` and `EXECUTE`. A value typed into the query gets its own plan, and the app can get a generic plan. See [Dev lied to you](https://github.com/erikdarlingdata/claude-plugins/blob/main/plugins/postgres-before-you-ship/skills/postgres-before-you-ship/cards/dev-lied-to-you.md). A prepared statement gets a custom plan for each of its first five runs. From the sixth run on it can switch to a generic plan, and the values that run first decide which one it keeps.
- The values that make the query slow are often not the values you were given. Find them before you call the query reproduced. If no source shows the slow values, ask the user.
- Run the values that match few rows and the values that match many, in both orders. Run each at least six times, on a new connection for each order, because a prepared statement lives in one connection.
- Compare the plan shape and the run time with production. If the plan shape is different, or the run time is not roughly the same, stop and tell the user. Results from a repro that does not match production do not apply to production.

## 4. Write variants

- Write three to six variants. Each variant tests one idea: a rewrite, an index, extended statistics, or a setting that you can explain.
- Put the original first. Every variant is compared to the original.
- Use the `postgres-before-you-ship` cards for ideas. Read the trade-offs on a card before you use its idea.
- PostgreSQL has no query hints. A planner setting such as `enable_nestloop = off` is a way to learn which plan is possible. It is not a fix to recommend, because it applies to every query in its scope.

## 5. Compare the variants

Do the whole comparison as one script on one connection. A temp table is gone when its connection closes.

1. Read every variant before you run it. The comparison runs each variant as your role.
2. Create a temp table of the results of each variant, with `CREATE TEMP TABLE ... AS`. The original comes first.
3. Compare the results of each variant with the results of the original. Use `EXCEPT ALL` in both directions, because `EXCEPT` ignores duplicate rows. Then run it again on `r::text` for each row `r`, because equal values can print differently. On 18.7, `numeric(12,1)` and `numeric(12,2)` columns matched under `EXCEPT ALL` and failed on the text. Compare the column types of the two tables with `format_type(atttypid, atttypmod)` from `pg_attribute`. Treat a type difference as a difference.
4. Check the comparison itself before you trust a match. Run it on a copy of the results of the original. First remove one row, then add one duplicate row, then change one value. All three must show as different. On 18.7, each did, and plain `EXCEPT` missed the duplicate.
5. The original must return rows, and the inputs must reach every branch of the query. Two empty results always match.
6. The comparison ignores row order. If the original has an `ORDER BY`, check that each variant keeps it. A `LIMIT` with an `ORDER BY` that has ties can return different rows on each run. If a variant does not match, check whether the rows that differ are tied.

For the timing:

- Time with `EXPLAIN (ANALYZE, BUFFERS, TIMING OFF)` and read `Execution Time`. It leaves out the time to send rows. If a variant changes the rows or columns that come back, add `SERIALIZE`, which exists in PostgreSQL 17 and later ([release notes](https://www.postgresql.org/docs/17/release-17.html)). Or time the statement from the client too. `EXPLAIN` never sends the rows, so it cannot show the network.
- Run each variant once without timing, so that every timed run starts with the data in memory. Then time each variant at least three more times. Report the median and the spread. PostgreSQL does not give the CPU time of a statement in SQL, so rank by elapsed time on a quiet server. Use the buffer counts and the temp block counts to explain a difference, not to rank.
- Run the comparison in both orders, original first and original last, with no restart inside a pair. A restart empties `shared_buffers`, so the run after it pays for cold reads that the run before it did not. Check `n_mod_since_analyze` and `last_analyze` before each pair. If autovacuum analyzed the table in the middle of a pair, the plans can differ for that reason.
- For a prepared statement, give every variant, the original included, the same start. Run each one with the values from step 3, in the same order, before you time anything. Then test each variant under `plan_cache_mode = force_custom_plan` and under `force_generic_plan`, so that you know what each plan type costs.
- For an index variant, create the index and run `ANALYZE` on the table, because an index on an expression has statistics only after it. Then run the comparison and drop the index. Then try the next index. If two index variants exist at the same time, you cannot tell which one made the difference.
- A variant that creates a temp table gets new statistics and a new plan on every run. Say so in the report, because part of its gain can be that.
- Do not restart the server, and do not drop the operating system's cache, on a server that other people or other agents use.

## 6. Report

- Show the whole comparison table before you recommend anything.
- If the results of a variant do not match the original, find out why and say why. A fast wrong answer is still wrong.
- Recommend one variant and give the reason.
- Say what the recommendation needs on production: a code change, a new index, a setting for a role, or new statistics. For an index, say what it costs on writes and storage, and that it needs `CREATE INDEX CONCURRENTLY` on a live table. See [Index work on a live table](https://github.com/erikdarlingdata/claude-plugins/blob/main/plugins/postgres-before-you-ship/skills/postgres-before-you-ship/cards/index-work-on-a-live-table.md). Do not make the change on production.
- Read the plan of the winning variant and say where the remaining time goes. That is the next round.

## 7. Verify on production

Do this after the change ships. It only reads.

- Judge the change by total cost, calls times the change in the mean, and not by a percent per call. A large percent on a rare query can be noise. A tiny change on a query that runs all day can be real time. From `pg_stat_statements`, that is the change in `total_exec_time` for the window.
- `pg_stat_statements` keeps no history. Read it on a schedule and keep every read outside production, as in step 1. If a monitoring tool already keeps the history, use it.
- Compare against a normal baseline with stated dates. Use the same weekdays and hours, and at least one full day. Use several days for a query that runs in a few milliseconds. Skip a holiday, an incident and a bulk load. A short check can show harm, but it cannot prove a saving.
- Use a control. Compare a changed database with its own earlier window, and with an untouched database or server in the same window. Another database on the same server is a control for server load, not a matched pair.
- Zero is not a pass. Before you trust an empty read, prove it can return rows. The statement can have a new `queryid` and new text after the release, so look for the new entry. Check the right database (`dbid`) and the right hours, and a window where the event is known to occur.
- Prove that the change is live where you measure: the running build, the setting, or the index. For a setting, `SHOW` it as the role that runs the query, and for an index, `idx_scan` in `pg_stat_user_indexes` must rise. A green deploy job is not proof.
- Change one thing at a time for each database. State the price of the change, such as slower writes for an index, so that a reviewer does not read it as harm.

## Stop and ask when

- You do not know which server is the copy.
- You have no source for step 1, or no way to get the plan in step 2.
- The repro does not match production.
- The best variant needs a change on production.
- Three rounds in a row did not make it faster.
