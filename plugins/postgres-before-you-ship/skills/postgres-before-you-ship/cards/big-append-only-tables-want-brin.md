# Big append-only tables want BRIN

Where it sits in the chart: A table > A new table > "Does it only grow, and get read by date range?" (Events, orders, logs: a month at a time out of years)

Core Postgres has no columnstore. For reporting over a big table that mostly grows at the end, like posts, orders, or events, the closest built-in tool is a BRIN index (block range index). It stores the lowest and highest value for each range of 128 pages, so it's tiny, and a query for one month skips every range whose values can't include that month.

It only works while the table's physical order follows the column, the way a creation date does in a table that's only ever appended to. For everything else, a B-tree, partitioning by date, or a summary table you maintain yourself does the job a columnstore does in SQL Server.

## What it costs

Almost nothing to keep. The BRIN index on `posts.creationdate` was 112 kB, against 79 MB for a B-tree on the same column. It's lossy, though: it points at whole page ranges, and the query rechecks every row in them.

## What it risks

Rows that land out of order. Updates that move rows to new pages, backfills of old data, and inserts into space freed by deletes all mix old and new values in the same ranges, and every mixed range matches more queries. Check `pg_stats.correlation` for the column: 1.000 for `creationdate` here, 0.62 for `lastactivitydate`. And ranges added since the last vacuum aren't summarized, so they're always read. Create the index `WITH (autosummarize = on)` on a table that keeps growing.

## How fast it works

Immediate. Counting one month of posts read 355,000 buffers with no index, in 0.8 to 2.2 seconds. The BRIN index cut it to 28,000 buffers and 116 to 150 ms. A B-tree did a little better, 19,500 buffers and 68 to 101 ms, at 700 times the size.

## When it backfires

A BRIN index on a column that doesn't follow the table's order. On `lastactivitydate`, which changes every time a post gets activity, the planner still chose the BRIN index for a one-month query. It read 240,000 buffers and rechecked 2.4 million rows to find 140,000, in 750 to 930 ms, not far off the Seq Scan.

## Evidence

Demo code and measurements: [evidence/big-append-only-tables-want-brin.md](../evidence/big-append-only-tables-want-brin.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: BRIN Indexes](https://www.postgresql.org/docs/current/brin.html)
- [PostgreSQL documentation: pg_stats (correlation)](https://www.postgresql.org/docs/current/view-pg-stats.html)
