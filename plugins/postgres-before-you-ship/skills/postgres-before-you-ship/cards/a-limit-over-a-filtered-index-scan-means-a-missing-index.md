# A Limit over a filtered index scan means a missing index

Where it sits in the chart: A query > Closes its transactions > It reads data > An existing query > "Is there a Limit over an Index Scan with a Filter?" (ORDER BY ... LIMIT walking an index and throwing rows away)

`ORDER BY ... LIMIT` tells Postgres it can stop once it has enough rows. When an index matches the `ORDER BY` but not the `WHERE`, the planner can walk that index in order, check each row against the filter, and stop at the fifth match. It bets the matches are spread evenly, so they turn up early. When they're rare, or all sit at the far end of the index, the walk reads most of the table one row at a time.

The estimated plan looks cheap, because its costs assume the bet pays off. The actual plan shows a Limit over an Index Scan with a `Filter` and a huge `Rows Removed by Filter`.

Index the filter column, then the sort column, in that order. `EXISTS` and `NOT EXISTS` don't make this bet when Postgres turns them into joins. Without an index, they get a hash join, and [a Seq Scan inside a loop](a-seq-scan-inside-a-loop-is-an-index-you-didn-t-create.md) is the pattern to watch for there.

## What it costs

One index, on the column in the `WHERE` clause followed by the column in the `ORDER BY`, so the rows come out of it already filtered and in order.

## What it risks

Trusting the estimated plan. In the test on **Postgres 19**, the Limit's cost was 75,338, against 268,615 for the parallel index scan and Gather Merge underneath it, because Postgres expected 18 votes for the post spread across the table. The fifth one sits past 93% of the table in id order, and the actual plan showed all 9.46 million rows removed by the filter.

## How fast it works

Immediate. The first five votes for a post whose votes came late took 0.8 to 2.4 seconds. With an index on `(postid, id)`, they took 0.04 to 0.09 ms and read 7 buffers.

## When it backfires

A new index for one query on a table that's written to all day. If an existing index already leads with the column, look at why the plan isn't using it, and if one almost works, widen it instead. Every new index is part of [the write tax](the-write-tax.md).

When the index can't go in, `ORDER BY v.id + 0` hides the sort column from the planner, so it can't walk the primary key: a parallel Seq Scan and a sort, 270 to 410 ms in the test. That gives up the early finish for every post, including the ones whose votes do come early.

## Evidence

Demo code and measurements: [evidence/a-limit-over-a-filtered-index-scan-means-a-missing-index.md](../evidence/a-limit-over-a-filtered-index-scan-means-a-missing-index.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Indexes and ORDER BY](https://www.postgresql.org/docs/current/indexes-ordering.html)
- [PostgreSQL documentation: Multicolumn Indexes](https://www.postgresql.org/docs/current/indexes-multicolumn.html)
