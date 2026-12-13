# Postgres compresses values, not pages

Where it sits in the chart: An index > A new index > "Should it be compressed?" (TOAST, lz4, and B-tree deduplication)

Postgres has no row or page compression. What it has is TOAST: when a row gets bigger than about 2 kB, Postgres compresses its largest values, and moves them out to a separate table if that isn't enough, and everything smaller is stored as it is. In the Stack Overflow posts, that meant about 225,000 of 3.68 million bodies were compressed, and the other 94% sat in the table uncompressed, which is why the table is 2.7 GB and its TOAST table a fraction of that.

Indexes get one trick of their own: B-tree deduplication (**Postgres 13** and later) stores a repeated key once with a list of rows, so an index on a column with many duplicates shrinks a lot. Past that, anything more takes an extension or the file system.

## What it costs

CPU, for the values that get compressed: every write compresses them and every read that touches them decompresses them. A query that never selects the big column never pays to decompress or fetch it, since Postgres only does that for values a query uses.

## What it risks

Expecting it to shrink a table of short rows. It won't touch them. And changing a column's compression method only applies to values written afterward, and copying a value doesn't recompress it: in the test, `INSERT ... SELECT` into an `lz4` column kept the old `pglz` values exactly as they were, until the copy changed them (`body || ''`).

## How fast it works

Choose `lz4` over the older `pglz` when you can. **Postgres 19** makes it the default for new values, and **18** defaults to `pglz`. Copying every post body, recompressing as it went, took 27 to 30 seconds with `lz4` against 36 with `pglz`, and reading every body back took 3.7 to 4.5 seconds against 4.8 to 6.5. The `lz4` table came out 1.7% bigger.

Deduplication made the index on `posts (owneruserid)` 29 to 38 MB, against 79 MB with `deduplicate_items = off`.

## When it backfires

Selecting the big column when you don't need it. Every compressed value a query returns gets decompressed, and every moved-out one gets read from the TOAST table. [Ask for less](ask-for-less.md) has the numbers.

## Evidence

Demo code and measurements: [evidence/start-with-page-compression.md](../evidence/start-with-page-compression.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: TOAST](https://www.postgresql.org/docs/current/storage-toast.html)
- [PostgreSQL documentation: default_toast_compression](https://www.postgresql.org/docs/current/runtime-config-client.html#GUC-DEFAULT-TOAST-COMPRESSION)
- [PostgreSQL documentation: B-Tree Deduplication](https://www.postgresql.org/docs/current/btree.html#BTREE-DEDUPLICATION)
