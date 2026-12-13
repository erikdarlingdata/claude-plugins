# CTEs aren't temp tables

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "Reaching for a CTE or a temp table?" (When each one helps)

A [CTE](https://www.postgresql.org/docs/current/queries-with.html) (common table expression) behaves two ways in Postgres, and how many times you reference it decides which. Referenced once, it gets folded into the query that uses it, like a view, and filters from the outer query get pushed into it. Referenced more than once, it runs once and the result gets stored, and the outer query's filters stay outside. Filter a stored CTE down to one row and it still produces every row, because the filter can't get inside. A stored CTE has no indexes, and no statistics of its own (on **Postgres 17** and later it borrows the underlying columns'). A temp table can have both, once you `ANALYZE` it and index it.

And CTEs don't make queries more readable. Formatting does.

## What it costs

A temp table costs a write, new catalog entries every time it's created, and an `ANALYZE` before the planner knows what's in it. It buys a stored result, statistics, and indexes. An inlined CTE costs nothing extra. A stored one keeps its result in memory up to `work_mem`, and past that it goes to temp files: 21 MB of them in the demo below, to return one row.

## What it risks

The reference count decides, so a later change can flip it. Add a second reference to a CTE that was fast, and it goes from inlined to stored without anyone touching the CTE itself.

## How fast it works

Immediate. `MATERIALIZED` and `NOT MATERIALIZED` take effect the next time the query is planned.

## When it backfires

Forcing `NOT MATERIALIZED` on an expensive CTE that's referenced several times runs it once per reference: a count referenced twice read 552 buffers instead of 276. It also can't stop a CTE from being stored when it calls a volatile function, like `RANDOM()` or `NEXTVAL()`, or when it changes data.

## Evidence

Demo code and measurements: [evidence/ctes-aren-t-temp-tables.md](../evidence/ctes-aren-t-temp-tables.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Common Table Expression Materialization](https://www.postgresql.org/docs/current/queries-with.html#QUERIES-WITH-CTE-MATERIALIZATION)
