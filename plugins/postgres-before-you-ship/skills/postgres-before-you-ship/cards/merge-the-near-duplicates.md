# Merge the near-duplicates

Where it sits in the chart: An index > Existing indexes > "Can these be merged?" (Consolidation without breaking the one query)

Two indexes that share a leading column and differ by a trailing column or some included columns can usually become one. The merged index serves both sets of queries. The near-duplicates got there one suggestion at a time, each added without looking at what already existed. Exact duplicates happen too, usually from an ORM migration and a hand-written script that each created the same index under a different name.

Postgres adds a wrinkle: B-tree deduplication keeps a narrow index on a column with repeated values small, so dropping it saves less than you'd expect, and an index with `INCLUDE` columns doesn't get deduplicated at all.

## What it costs

One build for the merged index, plus regression-testing the queries that used the indexes you drop. Build it `CONCURRENTLY`, and drop the old ones the same way.

## What it risks

Key order matters here too. An index on `(a, b)` and one on `(b, a)` look like duplicates in a sloppy audit and are nothing of the sort, so merge on definitions, not on column lists.

Never fold a unique index into a wider plain one. A unique index on `(a)` is a rule, and an index on `(a, b)` isn't: drop the unique one and duplicates of `a` go in with no error. If a unique index needs more columns, widen it with `INCLUDE`, which keeps the rule on the key.

## How fast it works

Immediate on write-heavy tables: one fewer index to maintain on every insert and non-HOT update. On posts, `(owneruserid)` was 29 MB against 111 MB for `(owneruserid, creationdate)`, so folding the narrow one into the wide one saved 29 MB of a 140 MB pair. `(owneruserid) INCLUDE (score)` was 80 MB, because it couldn't be deduplicated.

## When it backfires

If this backfires, you did something else too.

## Evidence

Demo code and measurements: [evidence/merge-the-near-duplicates.md](../evidence/merge-the-near-duplicates.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: pg_index](https://www.postgresql.org/docs/current/catalog-pg-index.html)
- [PostgreSQL documentation: B-Tree Deduplication](https://www.postgresql.org/docs/current/btree.html#BTREE-DEDUPLICATION)
