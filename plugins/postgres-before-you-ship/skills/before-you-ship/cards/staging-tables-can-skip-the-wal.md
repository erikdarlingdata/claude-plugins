# Staging tables can skip the WAL

Where it sits in the chart: A table > A new table > "Is it a staging table?" (Loaded, worked on, emptied, loaded again)

Every table in Postgres is a heap, so the SQL Server question of whether to have one doesn't come up. What does come up is the staging table: loaded, worked on, emptied, and loaded again, with nothing in it anyone would miss after a crash.

An `UNLOGGED` table skips the write-ahead log (WAL), so loading it writes the rows once instead of twice. The price is that Postgres can't recover it: after a crash it comes back empty, and standbys never get its rows. Empty a staging table with `TRUNCATE`, which hands its space back at once. A DELETE leaves every row behind as a dead row until vacuum gets to them.

For tables that live for years and take updates, the thing to plan is room on each page for new row versions, which [the write tax](the-write-tax.md) covers with fillfactor and HOT updates.

## What it costs

Nothing at load time, for a table you can afford to lose. Two million rows went into a logged table in about 2 seconds with 245 MB of WAL, and into an unlogged one in 1.3 to 1.5 seconds with a few kB.

## What it risks

Treating it like a real table. In the test, a crash (the server killed outright, then restarted) left the logged table with all 1,000 of its rows and the unlogged one with 0. Standbys don't get unlogged rows either, so a failover loses them, and a read on a standby errors out.

Load it, use it, and land the results in a logged table before anyone depends on them.

## How fast it works

The next load. Loads into any table also slow down with every index on it, so for a big reload, load first and create the indexes after.

## When it backfires

Emptying the staging table with DELETE. After deleting all two million rows, the table was still 193 MB, and counting its zero rows read all 24,682 pages in 180 to 190 ms, and dirtied every one of them, which means writing them all out again. `VACUUM` gave the space back, and `TRUNCATE` would have done it instantly.

## Evidence

Demo code and measurements: [evidence/staging-tables-can-skip-the-wal.md](../evidence/staging-tables-can-skip-the-wal.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: CREATE TABLE (UNLOGGED)](https://www.postgresql.org/docs/current/sql-createtable.html#SQL-CREATETABLE-UNLOGGED)
- [PostgreSQL documentation: TRUNCATE](https://www.postgresql.org/docs/current/sql-truncate.html)
- [PostgreSQL documentation: Populating a Database](https://www.postgresql.org/docs/current/populate.html)
