# Soft deletes are a filter on every query

Where it sits in the chart: A table > A new table > "Will rows be deleted, or just marked?" (is_deleted flags, and the filter every query needs)

A soft delete marks a row as deleted instead of removing it, usually with an `is_deleted` boolean. From then on, every query that wants live rows has to say `NOT is_deleted`, including queries written by people who've never heard of the column. Don't count on them remembering: put a view on top with the filter written in, and another for the deleted rows if anyone needs them.

Make the flag `NOT NULL`, because a nullable boolean has three states. And decide up front what happens to deleted rows, because until something moves them out, they sit in every index the table has.

## What it costs

A view, partial indexes for the active rows when they're the minority, and a partial unique index if each key can only have one active row. A unique index on `(email) WHERE NOT is_deleted` let a soft-deleted email be added again, and still stopped a second active copy.

## What it risks

Queries that don't show Postgres a filter it can match to the index's. `NOT is_deleted` and `is_deleted = false` used the partial index on both versions. `is_deleted IS NOT TRUE` and `is_deleted IS FALSE` used it on **Postgres 19**, which knows the column can't be NULL, and scanned on **Postgres 18**. `is_deleted = $1` scanned under a generic plan on both, because the plan has to work for `true` too. The view writes the filter one way for everybody.

## How fast it works

Immediate, for the queries that go through the view. With 80% of a million rows deleted, counting one month's active accounts read about 21,000 buffers with no index, 360 with an index on `created` that kept every row, and 12 with the same index limited to active rows, which was 4.4 MB against 21 MB. When deleted rows are a small share of the table, a partial index buys you little besides uniqueness.

## When it backfires

Never purging, and forgetting the children. `ON DELETE CASCADE` never fires on a soft delete, because nothing was deleted, so the rows that point at a deleted row stay live until something marks them too. Deleted rows pile up in the table and every index that isn't partial, and every scan reads them. Move them to an archive table after a retention period, in batches ([Think in batches](think-in-batches.md)), so the table stays sized for the rows people actually use.

## Evidence

Demo code and measurements: [evidence/soft-deletes-are-a-filter-on-every-query.md](../evidence/soft-deletes-are-a-filter-on-every-query.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Partial Indexes](https://www.postgresql.org/docs/current/indexes-partial.html)
- [PostgreSQL documentation: CREATE VIEW](https://www.postgresql.org/docs/current/sql-createview.html)
