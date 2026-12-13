# Widen before you add

Where it sits in the chart: An index > A new index > "Do you already have one that almost works?" (Widen vs add, near-duplicates)

Postgres doesn't suggest indexes, but plenty of tools and blog posts will, and they look at one query at a time. They'll happily ask for a near-duplicate of an index you already have: the same leading column, plus one more. Before adding a net-new index every darn time, check whether you can safely replace an existing one with a wider version instead. If the existing one is unique, widen it with `INCLUDE`, because adding a key column changes what it enforces.

## What it costs

Widening one index adds size and write overhead to that index. The `owneruserid` index on posts was 29 MB, and `(owneruserid, creationdate)` was 111 MB, because B-tree deduplication squeezes repeated values in a one-column index and can't when every entry is different. Adding the wide one next to the narrow one costs both: two copies of mostly the same data, maintained on every insert and stored in every backup.

## What it risks

Changing an existing index changes it for every query that uses it. The query that needed the original definition can regress. Counting one user's posts read 27 buffers from the narrow index and 65 from the wide one: still about 1 to 3 ms, but test it before you change it. And every column you add to an index takes HOT away from updates that change it. `creationdate` doesn't change, but a column like `lastactivitydate` would turn every activity update into [the write tax](the-write-tax.md).

## How fast it works

Immediate once built. The latest 10 posts for user 22656 took 11,000 buffers with only the narrow index, which found all 11,303 of the user's posts and sorted them, and 13 buffers with the wide index, which read them already in order. Inserting 263,051 posts wrote about 2.16 million WAL records with the narrow index, 2.19 million with the wide one in its place, and 2.44 million with both.

## When it backfires

Nothing to see here. Go widen something.

## Evidence

Demo code and measurements: [evidence/widen-before-you-add.md](../evidence/widen-before-you-add.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Multicolumn Indexes](https://www.postgresql.org/docs/current/indexes-multicolumn.html)
- [PostgreSQL documentation: B-Tree Deduplication](https://www.postgresql.org/docs/current/btree.html#BTREE-DEDUPLICATION)
