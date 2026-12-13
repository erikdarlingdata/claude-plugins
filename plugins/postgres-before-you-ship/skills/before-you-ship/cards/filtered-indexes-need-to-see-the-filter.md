# Partial indexes need to see the filter

Where it sits in the chart: An index > A new index > "Indexing only some of the rows?" (Partial indexes: open tasks, active rows, non-NULL values)

A partial index only holds the rows that match its `WHERE` clause, like the 1% of tasks still open. So it's small, cheap to keep up, and quick to read.

A query can only use it when Postgres can prove, while planning, that every row the query wants is inside the index's filter. Write the filter into the query, `NOT is_done`, and it matches. Postgres can also work out simple implications: an index on rows with `priority > 7` served a query for `priority > 8`, but not one for `priority > 6`.

Pass the filter in as a parameter, `is_done = $1`, and it depends on the plan. A custom plan knows the value and can use the index. A generic plan has to work for any value, including `true`, and can't.

## What it costs

Keeping the filter visible to the planner in the queries meant to use the index. Everything else in those queries can stay parameterized.

## What it risks

Spelling. The query's filter has to be one Postgres can match to the index's. `NOT is_done` and `is_done = false` both matched here, and the soft deletes card has the spellings that only **Postgres 19** matches. There's none of SQL Server's SET-option trap, where the wrong connection settings make writes to the table fail.

## How fast it works

Immediate, for the queries that match. One person's 1,429 open tasks took 4 buffers and about 0.2 ms from an 88 kB partial index. The same count under a generic plan read the whole table, 7,353 buffers, in 30 to 41 ms.

## When it backfires

Forcing generic plans. A prepared statement with `is_done = $1` got custom plans that used the index all seven times it ran, because a custom plan was always cheaper. With `plan_cache_mode = force_generic_plan`, the same statement scanned the table.

And a partial index that doesn't cover the query. When the count also needed a column the index doesn't carry, it still used the partial index but visited the table for each task: 1,432 buffers instead of 4.

## Evidence

Demo code and measurements: [evidence/filtered-indexes-need-to-see-the-filter.md](../evidence/filtered-indexes-need-to-see-the-filter.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Partial Indexes](https://www.postgresql.org/docs/current/indexes-partial.html)
- [PostgreSQL documentation: plan_cache_mode](https://www.postgresql.org/docs/current/runtime-config-query.html#GUC-PLAN-CACHE-MODE)
