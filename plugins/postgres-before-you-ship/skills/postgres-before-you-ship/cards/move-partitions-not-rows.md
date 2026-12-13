# Move partitions, not rows

Where it sits in the chart: A table > A new table > "Will old data get archived or purged in bulk?" (Months of history that age out on a schedule)

If a table will keep months or years of history and drop the oldest on a schedule, decide now whether to split it into partitions by date range.

Partitioned, retiring a year is `ALTER TABLE ... DETACH PARTITION`, which turns that partition back into a table of its own by changing the catalog, and then you drop it or keep it as an archive. Loading runs the same way in reverse: fill a table, then `ATTACH PARTITION` it.

Not partitioned, it's a giant DELETE, batched or not, for the life of the table, plus the vacuuming after it. That's the job partitioning is for, and converting a big table to partitioned later means moving every row, or attaching the whole table as one big partition that can only retire all at once.

It's a data management feature, not a performance feature. Queries that filter on the partition key skip the other partitions, and every query that doesn't scans all of them.

## What it costs

Discipline, from the first `CREATE TABLE`. Every unique index, the primary key included, has to contain the partitioning column, so an id can't be unique on its own: `unique constraint on partitioned table must include all partitioning columns`.

And a partition has to exist for every row that arrives. Keep the next one created ahead of time. A default partition catches strays, but it costs you the concurrent detach, below.

## What it risks

A default partition. `DETACH PARTITION ... CONCURRENTLY` refuses to run while one exists: `cannot detach partitions concurrently when a default partition exists`. And attaching a new range scans the default partition to make sure none of its rows belong in the new one.

## How fast it works

Milliseconds, whatever the size. Detaching 2008's 884,821 votes took 4 to 9 ms and wrote 74 to 82 kB of WAL. Deleting the same rows from the unpartitioned table took 0.8 to 0.9 seconds and wrote 92 MB, and left them all as dead rows for vacuum.

## When it backfires

The lock queue. A plain `DETACH PARTITION` needs an exclusive lock on the whole partitioned table, so it waits for every running query and open transaction that touched it, and everything after it waits behind it, including queries on other partitions. In the test, a query on 2010 waited 2.8 seconds behind a plain detach of 2008, which was waiting on a 4-second transaction. With `CONCURRENTLY`, the same query took its usual 150 ms.

`CONCURRENTLY` can't run inside a transaction block, and if it's interrupted, finish it with `DETACH PARTITION ... FINALIZE`.

## Evidence

Demo code and measurements: [evidence/move-partitions-not-rows.md](../evidence/move-partitions-not-rows.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Table Partitioning](https://www.postgresql.org/docs/current/ddl-partitioning.html)
- [PostgreSQL documentation: ALTER TABLE (DETACH PARTITION)](https://www.postgresql.org/docs/current/sql-altertable.html)
