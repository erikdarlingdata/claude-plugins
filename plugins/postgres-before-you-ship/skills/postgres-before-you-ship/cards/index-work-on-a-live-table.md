# Index work on a live table

Where it sits in the chart: A table > An existing table > "Touching indexes on a live table" (Building or dropping while people use it)

The index door covers what to build and what to drop. Doing either on a table people are using adds its own concerns.

A plain `CREATE INDEX` lets reads through and blocks every write to the table until it finishes. `CREATE INDEX CONCURRENTLY` lets writes through, at the price of two passes over the table and some waiting for other transactions. `DROP INDEX` and `REINDEX` have `CONCURRENTLY` versions too, and **Postgres 19** adds `REPACK (CONCURRENTLY)`, which rewrites a bloated table without blocking writes. It needs a primary key or another replica identity index, takes a brief exclusive lock at the end, and isn't MVCC-safe: a `REPEATABLE READ` transaction that started before it sees the table as empty afterward.

## What it costs

Concurrent builds take longer: 2.4 to 3.1 seconds on three million rows, against 1.4 to 1.5 for a plain build. They can't run inside a transaction block, and each one waits for every transaction that holds an older snapshot to finish, on any table.

That includes idle ones. With a `REPEATABLE READ` transaction left open after reading one badge, a concurrent build on an unrelated table waited until it committed. A `READ COMMITTED` transaction that had only read didn't hold it up.

## What it risks

A concurrent build that fails leaves its index behind. A `CREATE UNIQUE INDEX CONCURRENTLY` that hit a duplicate stopped with an error and left an index marked invalid in `pg_index`. The planner never uses it. Depending on where the build failed, writes may still be paying to maintain it, and a unique one can go on rejecting duplicate inserts, with an error from an index no plan shows. Drop it and try again, and check for invalid indexes after every deploy that builds one.

## How fast it works

With a writer updating one row every 50 ms, a plain build made it wait up to 1.1 to 1.2 seconds. A concurrent build kept its longest wait under 170 ms. On **Postgres 19**, `VACUUM FULL` shrank a bloated table from 639 MB to 426 MB in 6.2 seconds and blocked that writer for 6 seconds. `REPACK (CONCURRENTLY)` got the same result in 8.1 seconds, with the writer's longest wait under half a second.

## When it backfires

Two words: maintenance window.

Partitioned tables are how you end up in one by accident. `CREATE INDEX CONCURRENTLY` on a partitioned table is an error, `cannot create index on partitioned table ... concurrently`, and the tempting fallback, a plain `CREATE INDEX`, blocks writes to every partition. Create the index `ON ONLY` the parent, build each partition's index `CONCURRENTLY`, then `ALTER INDEX ... ATTACH PARTITION` each one. The parent's index turns valid when the last one is attached. `DROP INDEX CONCURRENTLY` doesn't work on a partitioned index either.

## Evidence

Demo code and measurements: [evidence/index-work-on-a-live-table.md](../evidence/index-work-on-a-live-table.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: CREATE INDEX (Building Indexes Concurrently)](https://www.postgresql.org/docs/current/sql-createindex.html#SQL-CREATEINDEX-CONCURRENTLY)
- [PostgreSQL documentation: REINDEX](https://www.postgresql.org/docs/current/sql-reindex.html)
- [PostgreSQL 19 release notes](https://www.postgresql.org/docs/19/release-19.html)
