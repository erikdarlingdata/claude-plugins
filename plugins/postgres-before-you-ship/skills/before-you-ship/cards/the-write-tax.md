# The write tax

Where it sits in the chart: An index > A new index > "What does this index cost to keep?" (The write tax nobody budgets for)

Every index is a separate copy of some of your data, on disk and in memory. Postgres adds to it on every insert, and on every update that isn't a [HOT](https://www.postgresql.org/docs/current/storage-hot.html) (heap-only tuple) update. An update is HOT when it changes no indexed column (BRIN indexes aside, on **Postgres 16** and later) and the new row version fits on the same page, and then Postgres skips every index. Change one indexed column, and every index on the table gets a new entry, including the ones on columns you didn't touch. That's all true, and none of it is a reason to be scared of indexes. The goal is an index whose creation and maintenance cost gets amortized over the many queries it makes faster. Enjoy responsibly.

## What it costs

Storage, WAL (write-ahead log) volume, backup size, and vacuum time all grow with every index, because vacuum has to clean each one. So does memory: Postgres reads an index's pages into shared buffers to add to it, whether any query ever reads from it or not.

## What it risks

The danger is cumulative, and the new index doesn't only cost its own upkeep. An index on a column your updates change takes HOT away from those updates, so every other index on the table pays too. In the demo below, one index that no query read turned 10,000 HOT updates into 10,000 regular ones and added 40,000 index entries across four indexes.

The planner can start using the new index for other queries too, and some of them can be worse off with it.

## How fast it works

Immediate. The next query that can use it, uses it, and so does every query you didn't test.

## When it backfires

Intentionally left blank.

## Evidence

Demo code and measurements: [evidence/the-write-tax.md](../evidence/the-write-tax.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Heap-Only Tuples (HOT)](https://www.postgresql.org/docs/current/storage-hot.html)
- [Postgres Performance Boost: HOT Updates and Fill Factor](https://www.crunchydata.com/blog/postgres-performance-boost-hot-updates-and-fill-factor)
