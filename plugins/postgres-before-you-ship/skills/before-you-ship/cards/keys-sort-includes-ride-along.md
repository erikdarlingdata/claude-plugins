# Keys sort. Includes ride along.

Where it sits in the chart: An index > A new index > "Key columns or included columns?" (What each one costs)

Key columns are ordered. Columns in `INCLUDE` (**Postgres 11** and later) are along for the ride. If your query has an `ORDER BY`, those columns belong in the keys, after the columns it filters with equality, so the index hands rows back already sorted.

Included columns are for covering: when every column the query needs is in the index, Postgres can answer with an Index Only Scan and skip the table. It still has to check the visibility map (a bit per page saying every row on it is visible to everyone), and pages changed since the last vacuum send it to the table anyway, which shows up as `Heap Fetches`.

## What it costs

Key columns are carried up the B-tree and cost more than includes, which live only at the leaf level. If nothing needs a column's order or needs to search on it, don't promote it to the keys. And an index with `INCLUDE` columns is never deduplicated, so on a key with many repeats it can be several times the size.

## What it risks

An index removes the sort only for the order it's built in, or that order fully reversed, since Postgres reads indexes backward too. Asking for one more column than the index sorts by got an Incremental Sort on top, which only sorts within groups that are already in order and cost almost nothing here, but any other order sorts in full.

And the visibility map. After updating one user's 11,303 posts, counting them through the index made 18,900 to 21,800 heap fetches and took about 200 ms. After a `VACUUM`, 0 heap fetches and 2.5 ms.

## How fast it works

Immediate. A user's 20 best posts, from an index on `(owneruserid) INCLUDE (score, creationdate)`, read all 11,303 of that user's entries and sorted them, in 2 to 2.6 ms. From `(owneruserid, score) INCLUDE (creationdate)`, it read 20 entries backward, in 17 buffers and under 0.06 ms.

## When it backfires

Putting the `ORDER BY` columns ahead of an equality filter. The order that works is equality, then ordering, then range. Get it backwards and you can trade the sort for a scan. With `(score, owneruserid)` as the only index Postgres could use, it chose a Seq Scan of all 3.7 million posts to find a user's 5, in 1.2 seconds.

## Evidence

Demo code and measurements: [evidence/keys-sort-includes-ride-along.md](../evidence/keys-sort-includes-ride-along.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Index-Only Scans and Covering Indexes](https://www.postgresql.org/docs/current/indexes-index-only-scans.html)
- [PostgreSQL documentation: The Visibility Map](https://www.postgresql.org/docs/current/routine-vacuuming.html#VACUUM-FOR-VISIBILITY-MAP)
