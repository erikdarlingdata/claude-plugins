# A Seq Scan inside a loop is an index you didn't create

Where it sits in the chart: A query > Closes its transactions > It reads data > An existing query > "Is a Seq Scan running inside a Nested Loop?" (Postgres reading a whole table for every outer row)

When a query looks rows up in a table with no index on the column it searches, Postgres reads the whole table to find them. In a plain join, that's one scan feeding a Hash Join. A [LATERAL](https://www.postgresql.org/docs/current/queries-table-expressions.html#QUERIES-LATERAL) subquery with `LIMIT` can't become a hash join, so the Seq Scan sits on the inner side of a Nested Loop and runs once for every outer row. Postgres doesn't build itself a temporary index, so it reads the table again, every loop, every time the query runs.

The plan tells you the index it needed. The column in the Seq Scan's `Filter` that's compared to the outer row is the key, and any column the subquery sorts on goes after it.

## What it costs

One index, with the filter column first and the sort column after it, plus the write tax.

## What it risks

Building only the filter column. An index on `postid` alone removed the scan but left a Sort for every post. That was cheap at nine votes a post, but for the busiest user's 11,303 posts the lookups read 80,340 buffers, against 36,658 with `creationdate` in the key.

## How fast it works

Immediate. For one user's 10 posts, the query went from 4 to 5.6 seconds and 649,931 buffers to 0.2 ms and 47 buffers.

## When it backfires

An index with the right columns in the wrong order. On (`creationdate`, `postid`), skip scan (**Postgres 18** and later) made the index usable, and it took 3,952 index searches and 11,876 buffers to find the same 10 rows.

## Evidence

Demo code and measurements: [evidence/a-seq-scan-inside-a-loop-is-an-index-you-didn-t-create.md](../evidence/a-seq-scan-inside-a-loop-is-an-index-you-didn-t-create.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: LATERAL Subqueries](https://www.postgresql.org/docs/current/queries-table-expressions.html#QUERIES-LATERAL)
- [PostgreSQL documentation: Multicolumn Indexes](https://www.postgresql.org/docs/current/indexes-multicolumn.html)
