# The most dangerous ALTER

Where it sits in the chart: A table > An existing table > "Changing a data type" (The one that locks the table)

Changing a column's data type usually rewrites every row and rebuilds every index on the table, all under an `ACCESS EXCLUSIVE` lock that blocks every other query, reads included. Postgres rebuilds the indexes and constraints for you, so the ALTER goes through. A view that uses the column stops it cold, as [Mind your query consumers](mind-your-query-consumers.md) showed.

The common exceptions are catalog-only: a longer `varchar(n)`, `varchar` to `text`, and more digits of `numeric` precision with the same scale. `integer` to `bigint` is not one of them. On a big, busy table it's an outage with a change inside it.

## What it costs

WAL and time proportional to the table and its indexes, twice the space while the new copy is built, and blocking for the whole duration. Budget a maintenance window, not a deploy slot.

## What it risks

Some conversions also quietly change meaning: precision, collation, truncation. The performance pain at least announces itself. The semantic drift doesn't.

## How fast it works

The safe pattern is slower on purpose: add the new column, keep it in sync with a trigger, backfill in batches, build its unique index `CONCURRENTLY`, then swap names in one short transaction, and move the identity or the sequence to the new column in that same transaction. Every column that references the key needs the same change. Days of calm instead of hours of hostage negotiation.

On a million rows, the plain `integer` to `bigint` ALTER took 3.4 to 3.7 seconds of total lockout. The swap at the end of the safe pattern held its locks for under 30 ms.

## When it backfires

Assuming every type change is a rewrite, or that none are. Widening a `varchar` took 1.6 ms and kept the same file. `integer` to `bigint` on the same table wrote a new one. Check `pg_relation_filenode()` before and after on a production-sized copy, and you'll know which one you've got.

## Evidence

Demo code and measurements: [evidence/the-most-dangerous-alter.md](../evidence/the-most-dangerous-alter.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: ALTER TABLE (ALTER COLUMN TYPE, SET NOT NULL)](https://www.postgresql.org/docs/current/sql-altertable.html)
- [PostgreSQL documentation: CREATE INDEX CONCURRENTLY](https://www.postgresql.org/docs/current/sql-createindex.html#SQL-CREATEINDEX-CONCURRENTLY)
