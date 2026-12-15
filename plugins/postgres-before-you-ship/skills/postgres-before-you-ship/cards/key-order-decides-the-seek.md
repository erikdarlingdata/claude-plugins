# Key order decides the seek

Where it sits in the chart: An index > A new index > "What order do the key columns go in?" (Why isn't Postgres using my index?)

A B-tree index is sorted by its first column, then by the second within each value of the first, and so on. A query can go straight to the entries it needs through the leading columns it filters with equality, plus one range on the column after them. A range on a later column only filters entries the scan reads anyway.

**Postgres 18** softened that with skip scan. When a query doesn't filter on the leading column, Postgres can search the index once for each of its distinct values. That's cheap when there are a handful, like a post type, and ruinous when there are hundreds of thousands, like an owner.

Selectivity (how few rows a value matches) is a reasonable place to start, but it isn't a rule. What you're designing for is the query pattern: what it filters on, what it sorts by, and which values people search for.

## What it costs

The entries are the same in any order, but the upkeep isn't. A million rows inserted in date order left an index that leads with the date at 30 MB, with its pages 90% full. The same rows in an index that leads with the owner landed all over it: 38 MB, 71% full, and about a fifth more WAL for the index. That's a tiebreaker. The benefit still depends on getting the order right for the queries, so a wrong order is full price for a fraction of the payoff.

## What it risks

With two ranges, only one can bound the scan. Posts with a score of 50 or more from June 2010: an index on `(creationdate, score)` searched once and read all 171,841 June entries to keep 3,421, in 680 buffers. One on `(score, creationdate)` skip-scanned 88 distinct scores, in 1,026 buffers. Both were fast here, and which one wins depends on the values people pass in.

## How fast it works

Immediate. Counting one day's posts took 21 buffers and about 1 ms with an index that leads with `creationdate`. With `creationdate` second behind `posttypeid`, skip scan needed 5 searches and 54 buffers. Behind `owneruserid`, it needed 1,206 searches and 15,000 buffers, 63 to 135 ms, and the planner chose it anyway.

## When it backfires

Treating "most selective column first" as the rule. It's a fine place to start, and it falls apart quickly. A selective range column can land ahead of an equality column, or ahead of the `ORDER BY` columns, and cost you the direct lookup or the sort you were trying to avoid. Count the rows each filter matches to see where you stand, then design for the whole query pattern, which the keys-and-includes card lays out.

## Evidence

Demo code and measurements: [evidence/key-order-decides-the-seek.md](../evidence/key-order-decides-the-seek.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Multicolumn Indexes (skip scan)](https://www.postgresql.org/docs/current/indexes-multicolumn.html)
- [PostgreSQL documentation: Indexes and ORDER BY](https://www.postgresql.org/docs/current/indexes-ordering.html)
