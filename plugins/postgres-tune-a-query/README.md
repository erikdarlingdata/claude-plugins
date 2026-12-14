# Postgres: Tune A Query

A skill that makes Claude tune one slow PostgreSQL query or function in a fixed order. Every test runs on a copy of the database. It is the PostgreSQL counterpart of `sqlserver-tune-a-query` in this marketplace.

```
/plugin install postgres-tune-a-query@erikdarling
```

The skill is model-invoked. Name a slow query, a `queryid`, a function, or a slow screen, and ask why it is slow or how to make it faster.

## The steps

1. Find it. Claude ranks queries by the change in `pg_stat_statements` between two reads, not by the totals. It does not compare windows by `max_exec_time`, because the minimum, maximum and standard deviation cover the life of the entry. It checks whether the query got slow on a specific day.
2. Read the plan. Claude uses `EXPLAIN (ANALYZE, BUFFERS)` on the copy, and it writes down where the time goes. It checks whether the time is in the plan at all. `total_exec_time` includes time spent waiting for a slow client (`ClientWrite`). It checks that the lock wait logging is on before it trusts an empty lock wait read.
3. Reproduce it on the copy. Claude runs as the role that runs the query in production. It uses the parameter values that make it slow, through `PREPARE` and `EXECUTE`. It checks `n_mod_since_analyze` and `last_analyze` on both servers. If the repro does not match production, Claude stops.
4. Write variants. Claude writes three to six, one idea each, with the original first.
5. Compare the variants. Claude compares the results of each variant with the original. It uses `EXCEPT ALL` in both directions, on the rows and on the text of each row. It checks the comparison with a removed row, a duplicate row and a changed value. It times each variant at least three times, in both orders, with no restart inside a pair.
6. Report. Claude shows the whole table and explains every variant whose results do not match. It recommends one variant and says where the remaining time goes.
7. Verify on production. After the change ships, Claude judges it by total cost over a baseline of stated dates, with a control. It proves that the change is live. It also proves that an empty read can return rows.

The skill stops and asks in these cases:

- Claude does not know which server is the copy.
- Claude has no source for step 1, or no way to get the plan in step 2.
- The repro does not match production.
- The best variant needs a change on production.
- Three rounds in a row did not make the query faster.

## What it uses

None of these is required.

| Step | Tools |
| :- | :- |
| Find it | `pg_stat_statements`, `pg_stat_activity`, the server log, or the `get_pg_*` reads of the Performance Monitor MCP server (Darling) |
| Read the plan | `EXPLAIN (ANALYZE, BUFFERS)`, `auto_explain`, and the `postgres-query-plans` plugin in this marketplace if you have it |
| Write variants | The `postgres-before-you-ship` plugin in this marketplace, for ideas and their trade-offs |

## The copy

Steps 1 and 2 only read. Steps 3 to 5 run queries, create indexes and drop them. The skill runs them only on the copy, which is a restored backup on a server that no user depends on. Step 7 only reads production.

`EXPLAIN (ANALYZE)` runs `INSERT`, `UPDATE`, `DELETE` and `MERGE` for real. The skill is for queries that read data. If the slow statement changes data, the skill asks you how to test it on the copy.

The skill is an instruction, not a lock. Run Claude with a role that cannot change production.

## Copilot CLI

The skill also works in GitHub Copilot CLI:

```
copilot plugin install postgres-tune-a-query@erikdarling
```
