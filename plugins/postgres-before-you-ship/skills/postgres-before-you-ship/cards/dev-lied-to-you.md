# Dev lied to you

Where it sits in the chart: A query > Closes its transactions > It reads data > An existing query > "It worked in dev" (Row counts, parameters, statistics)

A thousand rows and one friendly test parameter tell you nothing. Postgres plans from row counts and statistics, and on a dev table that small, every plan is a quick scan or a quick lookup, and the plan production gets never shows up.

Parameters add a second lie. A prepared statement gets a custom plan, built for the values it was given, on each of its first five executions. After that, Postgres compares the average cost of those custom plans with a generic plan built for no value in particular, and if the generic plan doesn't look more expensive, every later call gets it. Which way that goes depends on the values that ran first.

In the test, expensive values first made Postgres switch to the generic plan, and a cheap value after them took 1.6 seconds on a plan built for the average, where its own plan took 0.2, while cheap values first didn't switch in these runs. Each connection has its own prepared statements, so one connection in the pool can be in that state while the rest aren't.

## What it costs

Testing properly means production-sized data, and parameters that match few rows and many, in both orders, through a prepared statement the way the app sends them, at least six times each. Six, because the switch to a generic plan can only happen from the sixth execution on.

## What it risks

Thinking production statistics make dev data look like production. **Postgres 18** and later can dump optimizer statistics (`pg_dump --statistics-only`) and load them into another database, but the planner scales row estimates to the table's actual size on disk. A 1,000-row copy of the votes table, loaded with the 9.5-million-row table's statistics, estimated 850 rows for a vote type that has 7.86 million.

## How fast it works

`SET plan_cache_mode = force_custom_plan` works immediately: the cheap value went back to 160 to 180 ms on **Postgres 19**. Set it for a role, a transaction with `SET LOCAL`, or a function's `SET` clause, not server-wide. An index that makes one plan good for every value is the better fix when there is one. When there isn't, [EXECUTE in PL/pgSQL](only-search-what-was-asked-for.md) plans each call for its own values.

## When it backfires

Forcing custom plans everywhere. Every execution pays for planning, and for cheap statements that can cost more than running them. 100,000 primary key lookups in a PL/pgSQL loop took 0.3 seconds with the cached generic plan, and 1.4 to 1.5 seconds with `force_custom_plan`.

## Evidence

Demo code and measurements: [evidence/dev-lied-to-you.md](../evidence/dev-lied-to-you.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: PREPARE (custom and generic plans)](https://www.postgresql.org/docs/current/sql-prepare.html)
- [PostgreSQL documentation: plan_cache_mode](https://www.postgresql.org/docs/current/runtime-config-query.html#GUC-PLAN-CACHE-MODE)
- [PostgreSQL documentation: pg_dump --statistics-only](https://www.postgresql.org/docs/current/app-pgdump.html)
