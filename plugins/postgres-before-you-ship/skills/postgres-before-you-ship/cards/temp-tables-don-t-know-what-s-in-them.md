# Temp tables don't know what's in them

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "Loading a temp table?" (CREATE TEMPORARY TABLE for intermediate results)

Postgres has no table variables. Intermediate results go in temporary tables, which skip the WAL, live in a memory area private to the session (`temp_buffers`, 8 MB by default) until they outgrow it, and go away when the session ends.

What they're missing is statistics. Autovacuum can't see temp tables, so nothing analyzes them unless you do. Without that, the planner sizes the table from its pages on disk (and at least 10 pages for a small one), which gets the row count roughly right. Then it guesses at every filter on it: a third of the rows for a range, half a percent for an equality.

Run `ANALYZE` on a temp table after you load it and before the query that reads it.

## What it costs

One more statement. `ANALYZE` samples at most 30,000 rows at the default statistics target, so it stays cheap as the table grows: 100 to 150 ms for 1.4 million rows here.

## What it risks

Code that runs constantly and creates a temp table every time. Each one adds rows to the system catalogs, and dropping it leaves them dead until autovacuum gets there. 10,000 create-and-drop cycles of a three-column temp table with a primary key left 100,000 dead rows in `pg_attribute` and grew it from 536 kB to 4.2 MB. For calls that come thousands of times a minute, create the table once per session with `ON COMMIT DELETE ROWS`, or [pass an array](pass-lists-as-arrays.md) instead.

## How fast it works

The next query. A filter that kept 12,548 of 1.4 million rows was estimated at 489,600, so Postgres merge-joined them against all 3.35 million comments, in 460 to 670 ms on **Postgres 19** and 660 ms to 2 seconds on **Postgres 18**. After `ANALYZE`, the estimate was 12,042, and a Nested Loop that seeks the comments index took 80 to 110 ms on both.

## When it backfires

Big temp tables. Parallel workers can't read a temp table, because its pages live in one session's memory, so any part of a plan that reads one runs in the leader alone. Joining all 1.4 million rows to the comments got a serial Hash Join, in 1.5 to 2 seconds. The same rows in an unlogged table got a Parallel Hash Join, in 1 to 1.2 seconds, on a two-core VM.

The table was 68 MB against 8 MB of `temp_buffers`, too, so every scan read it again through the operating system. You can raise `temp_buffers` for a session, but only before that session touches its first temp table.

## Evidence

Demo code and measurements: [evidence/temp-tables-don-t-know-what-s-in-them.md](../evidence/temp-tables-don-t-know-what-s-in-them.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: CREATE TABLE (Temporary Tables)](https://www.postgresql.org/docs/current/sql-createtable.html)
- [PostgreSQL documentation: The Autovacuum Daemon](https://www.postgresql.org/docs/current/routine-vacuuming.html#AUTOVACUUM)
- [PostgreSQL documentation: temp_buffers](https://www.postgresql.org/docs/current/runtime-config-resource.html#GUC-TEMP-BUFFERS)
