# Look before you touch

Where it sits in the chart: A query > Closes its transactions > It reads data > An existing query > "What plan does it have today?" (Will your change blow it up?)

Before editing a query that runs fine, know what execution plan it has and why. The plan is Postgres's step-by-step recipe for running the query: which indexes it reads, in what order, and how it combines them.

Plain `EXPLAIN` shows estimates only. `EXPLAIN (ANALYZE)` runs the query and adds what happened: actual rows and loops and time for every node, and on **Postgres 18** and later, buffers without being asked. Compare estimated and actual rows node by node. Where they part ways is usually where the plan went wrong.

Check the values too. If the app sends parameters, Postgres can switch to a generic plan after five executions, and `EXPLAIN` with literals typed in won't show you that plan, but `EXPLAIN (GENERIC_PLAN)` will, on **Postgres 16** and later.

## What it costs

`EXPLAIN (ANALYZE)` runs the query, so it takes as long as the query does, and it runs writes for real. Wrap an UPDATE, DELETE, or INSERT in `BEGIN` and `ROLLBACK`. In production, use `auto_explain` with a duration threshold, so it only logs plans for the slow queries, not a setting that logs everything forever. With `log_analyze` on, every statement pays for the timing, logged or not, so turn `log_timing` off in production.

## What it risks

Trusting costs. They're unitless estimates, and they're never recalculated after the query runs, so when the row estimates behind them are bad, plans that look cheap are anything but.

## How fast it works

Fast. Actual time per node points at the slow branch, buffers say where the reads went, and `Rows Removed by Filter` says where work got thrown away. If the query runs too long to wait for, the dive shows what you can see while it's still running, which in Postgres is less than you'd like.

## When it backfires

Timing every node changes what you're measuring. A serial anti join over every user took 280 to 330 ms on its own, 460 to 470 ms under `EXPLAIN (ANALYZE)` on **Postgres 19**, and 620 to 640 ms on **Postgres 18**, which reads the clock more slowly. With `TIMING OFF`, which keeps the row counts and drops the per-node times, it was 320 to 340 ms on 19. So confirm small differences with `TIMING OFF`, or by timing the bare query.

## Evidence

Demo code and measurements: [evidence/look-before-you-touch.md](../evidence/look-before-you-touch.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Using EXPLAIN](https://www.postgresql.org/docs/current/using-explain.html)
- [PostgreSQL documentation: EXPLAIN](https://www.postgresql.org/docs/current/sql-explain.html)
- [PostgreSQL documentation: auto_explain](https://www.postgresql.org/docs/current/auto-explain.html)
