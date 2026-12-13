# MERGE's fine print

Where it sits in the chart: A query > Closes its transactions > It changes data > Is it a MERGE? > I'm sure > "What's the catch?" (Concurrency, NOT MATCHED BY SOURCE, full scans)

If you're still set on `MERGE`, know where it bites in Postgres:

- It isn't safe for concurrent inserts. Two sessions merging the same new key both find no match, both insert, and one gets a unique violation. It has no `ON CONFLICT`, so for upserts, use [INSERT ... ON CONFLICT](upserts-break-under-concurrency.md).
- `WHEN NOT MATCHED BY SOURCE` (**Postgres 17** and later) acts on every target row the source doesn't have. Feed it part of the data, and it treats the rest as gone.
- That same clause makes Postgres read the whole target table, because it has to find the rows with no match.

## What it costs

More code when you avoid it: an `INSERT ... ON CONFLICT` for the upsert part, and a separate DELETE with `NOT EXISTS` for the rows the source doesn't have.

## What it risks

Losing the one guard `MERGE` gives you for free, for source rows that would act on the same target row twice. An `UPDATE ... FROM` won't error on duplicate source rows, so check the source for duplicates yourself.

## How fast it works

In the test, four sessions racing to merge the same 500 new keys got 1,210 to 1,250 unique violations out of 2,000 calls, and `ON CONFLICT` got none. Merging one row into the users table read one index entry, and adding a `WHEN NOT MATCHED BY SOURCE` clause made it read all 298,611 users, in 175 ms.

## When it backfires

`WHEN NOT MATCHED BY SOURCE THEN DELETE` on a partial feed. With only sku 2 left in the price feed, the MERGE updated sku 2 and deleted skus 1 and 3, leaving one row in a table that had three. Run it with `RETURNING merge_action()` inside a transaction first, and look before you commit.

## Evidence

Demo code and measurements: [evidence/merge-s-fine-print.md](../evidence/merge-s-fine-print.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: MERGE](https://www.postgresql.org/docs/current/sql-merge.html)
- [PostgreSQL documentation: Read Committed isolation, MERGE included](https://www.postgresql.org/docs/current/transaction-iso.html#XACT-READ-COMMITTED)
