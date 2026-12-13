# Index both sides of an OR join, then split it

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "Joining on one column OR another?" (ON u.id = p.owneruserid OR u.id = p.lasteditoruserid)

A join that matches on one column or another reads naturally, and Postgres has more ways to run it than you'd think. With an index on each column, it nested-loops into a BitmapOr that reads both indexes for every outer row. Joining a whole table, **Postgres 18** and later can turn the `OR` into `= ANY` against the other table's primary key.

For a handful of rows at a time, splitting the join is still faster: one query per column, glued together with `UNION ALL`, so each half seeks its own index. That depends on the indexes, though. Without one on the second column, its half scans the whole table once per outer row.

## What it costs

An index on each join column, and a longer query. The `OR` turns into two SELECTs inside a `LATERAL` subquery, and you repeat every filter in both halves. If the query counts or sums anything, the second half also has to rule out the rows the first half already matched.

## What it risks

Duplicates. A post whose owner also last edited it matches the `OR` once and the `UNION ALL` twice. For users 1 to 1,000, the `OR` counted 71,432 posts and a plain `UNION ALL` 81,389. Ruling out the overlap in the second half, with `AND p.owneruserid IS DISTINCT FROM u.id`, brought it back to 71,432.

## How fast it works

Immediate, for a limited set of rows: the 1,000 users went from about 440 ms to about 108 ms. For all 298,611 users, the `OR` join and the split both took about 4 seconds, so there was nothing to win there.

## When it backfires

Ruling out the overlap with a column that allows NULLs. `AND p.lasteditoruserid <> u.id` in the owner half dropped every post that was never edited, and the count fell to 31,817, because a comparison with NULL is never true.

And splitting the join without an index on the second column. That half scanned 3.68 million posts for each user, and hadn't finished after 10 minutes. The `OR` join without the index took 2 seconds.

## Evidence

Demo code and measurements: [evidence/index-both-sides-of-an-or-join-then-split-it.md](../evidence/index-both-sides-of-an-or-join-then-split-it.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Combining Multiple Indexes](https://www.postgresql.org/docs/current/indexes-bitmap-scans.html)
- [PostgreSQL documentation: LATERAL Subqueries](https://www.postgresql.org/docs/current/queries-table-expressions.html#QUERIES-LATERAL)
