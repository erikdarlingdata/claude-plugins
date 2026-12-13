# Mind your query consumers

Where it sits in the chart: A query > Closes its transactions > It reads data > An existing query > "Who else depends on this?" (Apps, reports, views, other functions)

Performance tuning done right improves a query without changing its logic: same rows out, less work getting them. Queries do have to change sometimes, to fix bugs, take in new data, or shed vestigial data, but that's not performance work. The moment logic changes, consumers matter. API calls, reports, dashboards, ETL jobs, and other functions: a lot of them will never show up in anything Postgres tracks.

## What it costs

Time with the codebase. `pg_depend` records which views use which columns, and which functions do when they're written as `LANGUAGE sql` with a `BEGIN ATOMIC` body (**Postgres 14** and later). It knows nothing about PL/pgSQL bodies, SQL functions written between `$$` quotes, dynamic SQL, or the application. That part needs a thorough examination of the code, and it's the part everyone skips.

## What it risks

Missing a caller. A function that returns a table can't change its columns in place: `CREATE OR REPLACE` fails with `cannot change return type of existing function`, so you drop it and create it again, and every caller that named the old columns finds out at run time.

Postgres catches some of it for you. With a view on the column, `ALTER COLUMN ... TYPE` and `DROP COLUMN` both fail, and so does `DROP COLUMN` under a `BEGIN ATOMIC` function. A PL/pgSQL function and a quoted SQL function let the same `DROP COLUMN` through and broke the next time they ran.

## How fast it works

Slow on purpose: auditing callers can take days in a big codebase. Changes that keep the result contract identical, like rewrites, index changes, and settings, skip the consumer audit. They still need a regression check on the other queries that hit those tables.

## When it backfires

This space reserved for your excuses.

## Evidence

Demo code and measurements: [evidence/mind-your-query-consumers.md](../evidence/mind-your-query-consumers.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Dependency Tracking](https://www.postgresql.org/docs/current/ddl-depend.html)
- [PostgreSQL documentation: CREATE FUNCTION (BEGIN ATOMIC)](https://www.postgresql.org/docs/current/sql-createfunction.html)
