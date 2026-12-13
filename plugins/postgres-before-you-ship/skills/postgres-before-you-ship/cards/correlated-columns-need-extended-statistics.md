# Correlated columns need extended statistics

Where it sits in the chart: A query > Closes its transactions > It reads data > An existing query > "Is a row estimate wildly off on a two-column filter?" (City and zip, make and model: columns that move together)

Postgres keeps statistics on each column separately, and when a query filters on two columns, it multiplies their selectivities as if the columns had nothing to do with each other. For columns that move together, like city and zip code, that's badly wrong: one city's rows are one zip's rows, and multiplying the two shrinks the estimate a thousandfold.

`CREATE STATISTICS` tells Postgres to measure how columns relate. `dependencies` covers equality filters across the columns, and `ndistinct` covers `GROUP BY` on them. Both only take effect after the next `ANALYZE`.

## What it costs

A little more `ANALYZE` time, and an object to maintain per group of columns. They only work within one table, and dependencies only help equality and `IN` filters, not ranges.

## What it risks

Expecting them to fix every bad plan. A wrong row count is often only the first step of a bad plan, and how much fixing it matters depends on what sits above it. Here, the join the filter fed kept the same Hash Join either way, and only its estimate changed, from 1 row to 199 for 200.

## How fast it works

Immediate, after `ANALYZE`. Filtering a million addresses on one city and its zip code was estimated at 1 row and returned 1,000. With dependency statistics, the estimate was 992 to 997. Grouping by city and zip was estimated at 100,000 groups for 1,000, and with `ndistinct` at 1,000, which got a parallel plan: 116 to 127 ms instead of 171 to 196.

## When it backfires

Asking for every kind at once, which is also what you get when you leave the list off. With `(dependencies, ndistinct, mcv)` on the same two columns, the city-and-zip estimate stayed at 1 row on both **Postgres 19** and **18**. The `mcv` list kept the 100 most common combinations, this one wasn't among them, and Postgres used the list instead of the dependency. Test the estimate after you create them.

## Evidence

Demo code and measurements: [evidence/correlated-columns-need-extended-statistics.md](../evidence/correlated-columns-need-extended-statistics.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Extended Statistics](https://www.postgresql.org/docs/current/planner-stats.html#PLANNER-STATS-EXTENDED)
- [PostgreSQL documentation: CREATE STATISTICS](https://www.postgresql.org/docs/current/sql-createstatistics.html)
