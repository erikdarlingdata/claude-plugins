# Materialized views are a snapshot

Where it sits in the chart: An index > A new index > "Pre-computing an aggregate?" (Materialized views, and keeping them current)

A materialized view stores the result of a query, usually an aggregate or a join, so reading the answer gets cheap. Unlike a SQL Server indexed view, Postgres doesn't keep it current. It holds what was true at the last `REFRESH MATERIALIZED VIEW`, and every refresh runs the whole query again.

That suits answers that can be a little behind, refreshed on a schedule: dashboards, leaderboards, nightly totals. Writes to the tables underneath cost nothing extra. When the answer has to be current to the row, you're building a summary table and keeping it up to date with triggers, which moves the work to the writes the way an indexed view does.

## What it costs

The refresh, every time, at the price of the full query: 2 to 2.2 seconds here for per-user totals over 3.7 million posts. A plain refresh locks the view against reads while it runs. `REFRESH ... CONCURRENTLY` doesn't, but it took 3.4 to 3.7 seconds, and it needs a unique index on the view first.

## What it risks

Stale answers. After a new post for user 22656 was committed, the table said 11,304 posts and the view still said 11,303, until the next refresh. Put the refresh time somewhere the readers can see it, or they'll trust the numbers more than they should.

## How fast it works

Immediate, for reads. The top 10 users by total score took 355,000 buffers and 2.7 to 3.4 seconds from posts, and 13 buffers and 0.05 ms from the materialized view with an index on `score`.

## When it backfires

The plain refresh during business hours. While it ran, a one-row read of the view waited 1.2 seconds. With `CONCURRENTLY`, the same read took 1 ms. A concurrent refresh without the unique index refuses to start: `cannot refresh materialized view ... concurrently`.

## Evidence

Demo code and measurements: [evidence/materialized-views-are-a-snapshot.md](../evidence/materialized-views-are-a-snapshot.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Materialized Views](https://www.postgresql.org/docs/current/rules-materializedviews.html)
- [PostgreSQL documentation: REFRESH MATERIALIZED VIEW](https://www.postgresql.org/docs/current/sql-refreshmaterializedview.html)
