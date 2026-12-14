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

An index that bloats again after a `REINDEX`. A rebuild does not change what bloated the index. Look at `pg_stat_user_tables` first. When `n_tup_del` is close to `n_tup_ins`, rows are being deleted and put back. Every put-back writes new index entries while the old ones wait for vacuum.

In a test, one million rows were deleted and re-inserted over ten rounds. An index that started at 21.4 MB stayed at 21.4 MB when `VACUUM` ran after each round. It grew to 42.9 MB, with a leaf density of 45% against 90% when new, when `VACUUM` ran once at the end. Ten rounds of updating a column that no index covers left it at 21.4 MB, and 975,950 of the 1,000,000 updates were HOT, which writes no new index entries. So vacuum that keeps up, or an update in place instead of a delete and an insert, fixes the cause. The rebuild only resets the clock.

Measure before you rebuild. `pgstatindex()`, from the `pgstattuple` extension, reports `avg_leaf_density` and `leaf_fragmentation` for a B-tree index. It took 11 ms on a 42.9 MB index and 242 ms on a 428 MB one, both in cache, so its time grows with the index. Time it against `statement_timeout` on a copy, or in a quiet hour, before you point it at your biggest index. The [docs](https://www.postgresql.org/docs/current/pgstattuple.html) say its results are not an instantaneous snapshot, and by default only members of `pg_stat_scan_tables` can run it.

## Evidence

Demo code and measurements: [evidence/index-work-on-a-live-table.md](../evidence/index-work-on-a-live-table.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: CREATE INDEX (Building Indexes Concurrently)](https://www.postgresql.org/docs/current/sql-createindex.html#SQL-CREATEINDEX-CONCURRENTLY)
- [PostgreSQL documentation: REINDEX](https://www.postgresql.org/docs/current/sql-reindex.html)
- [PostgreSQL 19 release notes](https://www.postgresql.org/docs/19/release-19.html)
- [PostgreSQL documentation: pgstattuple](https://www.postgresql.org/docs/current/pgstattuple.html)
