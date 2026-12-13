# UNION ALL isn't always faster

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "Combining results with UNION?" (UNION, UNION ALL, and the duplicates in between)

`UNION` removes duplicate rows and `UNION ALL` doesn't, and removing them costs a sort or a hash over everything both halves return. When the halves can't overlap and neither repeats a row on its own (like the ids of posts of two different types), that work buys nothing. `UNION ALL` returns the same rows for less.

When the halves overlap a lot and the result feeds a join, the duplicates can cost more than removing them, because every copy gets joined again. Decide by what the results need to mean first, then test both with the rest of the query attached.

## What it costs

Knowing whether the halves can overlap. When a column like a type splits them and each half returns a key, `UNION ALL` is free. When they can overlap and you need each row once, `UNION` is the price of a correct answer.

## What it risks

`UNION ALL` where duplicates change the answer. Anything that counts or sums the combined rows counts every copy. That's how the split in [Index both sides of an OR join, then split it](index-both-sides-of-an-or-join-then-split-it.md) counted 81,389 posts where there were 71,432. Picking `UNION ALL` for speed is only safe when rows can't repeat, or when nothing after it cares.

## How fast it works

Immediate, in either direction. Counting 3.7 million posts from two halves that couldn't overlap took 390 to 420 ms with `UNION ALL` and 3.1 to 3.4 seconds with `UNION` on **Postgres 19**.

Feeding 4.9 million user ids into a join with the badges went the other way. On **Postgres 18**, `UNION` took 5.6 to 6.2 seconds, and `UNION ALL` took 35 seconds and sent 258 million rows out of the join. **Postgres 19** narrowed that by aggregating the badges before the join: 2.6 to 2.8 seconds against 3.6.

## When it backfires

Testing the halves on their own. Counted by themselves, the second test's halves came back in 1.2 to 1.5 seconds with `UNION ALL` and 2.1 to 2.6 seconds with `UNION`, and that's the opposite of the full query. The cost of the duplicates showed up in the join after them. So test with the whole query, and compare row counts in `EXPLAIN (ANALYZE)`.

## Evidence

Demo code and measurements: [evidence/union-all-isn-t-always-faster.md](../evidence/union-all-isn-t-always-faster.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Combining Queries (UNION, INTERSECT, EXCEPT)](https://www.postgresql.org/docs/current/queries-union.html)
- [SQL Server Query Performance Using Union vs Union All (Sometimes)](https://erikdarling.com/union-vs-union-all-sometimes/)
