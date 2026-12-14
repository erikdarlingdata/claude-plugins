# Vacuum has to keep up

Where it sits in the chart: A table > An existing table > "Is vacuum keeping up?" (Dead rows, autovacuum thresholds, big tables)

Every update and delete leaves dead rows behind, and autovacuum is what clears them, marks pages as all-visible for index-only scans, and keeps the table from growing for no reason. It starts on a table once the dead rows pass a threshold: 50 rows plus 20% of the table, by default, capped at 100 million on **Postgres 18** and later. On a big table, 20% is a lot of dead rows to scan past before anything happens.

Big, busy tables usually need their own, lower threshold, set on the table itself. And nothing about the threshold matters if something keeps vacuum from removing the rows, which is what [Long transactions keep dead rows around](long-transactions-keep-dead-rows-around.md) is about.

## What it costs

Vacuum's own I/O, more often. Autovacuum throttles itself so it doesn't swamp the server, and a lower threshold on a busy table means it runs more often against that table. That's usually the right trade: small, frequent vacuums are cheaper than large, rare ones.

A vacuum that finds dead rows also has to clean them out of every index on the table. By default (`INDEX_CLEANUP AUTO`) it skips the indexes when there are very few dead rows. [The docs](https://www.postgresql.org/docs/current/sql-vacuum.html) expect the cost of processing all of them to greatly exceed the benefit. Past that point it goes through every index. On two million rows with five indexes, a vacuum after one deleted row took 1 ms and left the indexes alone. With `INDEX_CLEANUP ON` the same vacuum took 56 ms and read all 24,359 index pages to remove that one row, against 2 heap pages. On **Postgres 18**, a vacuum skipped the indexes while dead rows sat on 228 pages (1.00% of the table). It went through them at 455 pages (2.00%). The docs only say "very few", but the source draws the line: vacuum skips the indexes when fewer than 2% of the table's pages have dead rows and the dead rows' IDs take less than 32 MB. That's a constant in the code on **18** and **19**, not a setting.

## What it risks

Changing the threshold server-wide. A setting that suits the hottest table makes autovacuum chase every small table too. Set it per table, with `ALTER TABLE ... SET`, on the tables that need it.

Changing the threshold on many tables at once. Every table that is now due joins the same queue, and autovacuum works through it a few tables at a time (`autovacuum_max_workers`, 3 by default). In a test, eight tables of a million rows each, with a third of the rows dead, all became due in one go. The first worker started about half a minute later and the first table finished at 74 seconds. Three workers were running from 152 seconds. At 320 seconds five of the eight were vacuumed, and the other three still had 333,333 dead rows each. Lower the threshold on the worst tables first, and let the queue drain before the next batch.

## How fast it works

Within a minute or so, which is how often autovacuum checks (`autovacuum_naptime`). After updating 10% of a two-million-row table, 200,000 dead rows were still there 75 seconds later at the default threshold, which wanted 400,050. With `autovacuum_vacuum_scale_factor = 0.02` on that table, autovacuum had run and cleared them within the next 90 seconds.

## When it backfires

Turning autovacuum off on a table to make a batch job faster, and forgetting to turn it back on. Dead rows pile up, index-only scans stop being index-only, and the table grows. Autovacuum also does the freezing that protects old rows from transaction ID wraparound, so leave it on, and if a job needs it out of the way, run a manual `VACUUM` when the job ends.

## Evidence

Demo code and measurements: [evidence/vacuum-has-to-keep-up.md](../evidence/vacuum-has-to-keep-up.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: The Autovacuum Daemon](https://www.postgresql.org/docs/current/routine-vacuuming.html#AUTOVACUUM)
- [PostgreSQL documentation: Preventing Transaction ID Wraparound Failures](https://www.postgresql.org/docs/current/routine-vacuuming.html#VACUUM-FOR-WRAPAROUND)
- [PostgreSQL documentation: Storage Parameters (autovacuum)](https://www.postgresql.org/docs/current/sql-createtable.html#SQL-CREATETABLE-STORAGE-PARAMETERS)
