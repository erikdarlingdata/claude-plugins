# Know how it runs today

Where it sits in the chart: A query > Closes its transactions > It reads data > An existing query > "How does it run today?" (Calls, duration, timeouts, and errors)

The plan says how a query runs. Its runtime stats say how it's been running: how often, how long it takes on average, how long on its best and worst runs, and how much it reads. Postgres has no Query Store, so the `pg_stat_statements` extension keeps running totals for each statement since its entry was created or last reset, and the server log has what it doesn't.

A query that averages 300 ms and sometimes takes 30 seconds is a different problem from one that always takes 2 seconds. Know which one you have before you change it, so you can tell whether the change helped.

## What it costs

`pg_stat_statements` has to be in `shared_preload_libraries`, which takes a restart, and then `CREATE EXTENSION` in a database you query it from. It keeps no plans, so pair it with [auto_explain](look-before-you-touch.md) for those. By default it only tracks top-level statements, not the ones inside functions, and it keeps 5,000 entries, dropping the least-used when it runs out.

## What it risks

Reading it as more than it is. Its numbers are totals since `stats_since`, with no history, so a mean covers last month and this morning alike. Take a snapshot before the change and diff against it. And it only counts runs that finish. In the test, a run cancelled by `statement_timeout` and a run that failed with division by zero weren't counted at all.

## How fast it works

Fast. One query gives you calls, mean, minimum, maximum, and standard deviation of execution time, rows, and buffers for every statement, and on **Postgres 19**, how many of those calls used a generic plan and how many a custom one. Those are your before numbers, the ones the change has to beat. Timeouts and errors come from the server log, which records the statement text by default but not its parameters.

## When it backfires

Comparing your own test runs to the app's numbers. Entries are grouped by the shape of the query, and a value typed into psql is a different shape from a parameter. In the test, the app-style prepared statement and the same query with the values typed in became two entries, and a parameter cast to `bigint` instead of `integer` made a third. Look up the app's entry, because yours can have a different plan, and see [The app picks your parameter types](the-app-picks-your-parameter-types.md) for why the types differ.

## Evidence

Demo code and measurements: [evidence/know-how-it-runs-today.md](../evidence/know-how-it-runs-today.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: pg_stat_statements](https://www.postgresql.org/docs/current/pgstatstatements.html)
- [PostgreSQL documentation: Error Reporting and Logging](https://www.postgresql.org/docs/current/runtime-config-logging.html)
