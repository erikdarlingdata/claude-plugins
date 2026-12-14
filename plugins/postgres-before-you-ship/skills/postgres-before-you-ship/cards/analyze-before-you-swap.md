# Analyze before you swap

Where it sits in the chart: Not on the chart. It follows [Staging tables can skip the WAL](staging-tables-can-skip-the-wal.md) and [Temp tables don't know what's in them](temp-tables-don-t-know-what-s-in-them.md). This one is for the table you load on the side and rename into place.

A table you just filled has no statistics. `CREATE TABLE ... AS`, `COPY` and `INSERT ... SELECT` into a new table leave `pg_class.reltuples` at `-1`, which means unknown, and `pg_stats` empty. The planner sizes the table from its pages on disk and then guesses at every filter on it. Autovacuum will analyze it, but on its own schedule, and the first queries after a rename run on the guesses.

So analyze the new table before you rename it into place:

```sql
CREATE TABLE public.orders_new AS SELECT ... ;

ANALYZE public.orders_new;

BEGIN;
ALTER TABLE public.orders RENAME TO orders_old;
ALTER TABLE public.orders_new RENAME TO orders;
COMMIT;
```

Statistics belong to the table, not its name. After the rename, `orders` had its four columns' statistics, and `orders_old` kept its own.

## What it costs

One statement. `ANALYZE` of a two-million-row table took 55 to 62 ms, which is nothing next to the load that came before it (2 seconds here). It reads a sample of the rows, not all of them.

## What it risks

Counting on autovacuum to do it. It analyzes a table once enough rows change, and it checks about once a minute. On **Postgres 18**, a freshly loaded two-million-row table was analyzed 81 seconds after the load in one test. In another it was still waiting after 102 seconds. Everything that ran in between ran on guesses.

## How fast it works

The next query. Take a join of the new table to a million-row customer table, filtered to the 90% of rows with `status = 'open'`. The scan of the new table was estimated at 2,453 rows per worker. Each worker found 600,000. Postgres chose a Nested Loop with an index lookup for each row, and it took 4.09 to 4.15 seconds. After `ANALYZE` the estimate was 750,111 per worker, the plan became a Parallel Hash Join, and the same query took 0.37 to 0.41 seconds.

## When it backfires

Analyzing after the rename instead of before it. By then queries are already using the new table on guesses, and the `ANALYZE` has to run while they do. Do it on the side, before the swap, so the table goes live with its statistics.

`ANALYZE` builds statistics for each column on its own. A filter on two columns that move together can still be misestimated afterwards, and [Correlated columns need extended statistics](correlated-columns-need-extended-statistics.md) is the card for that.

## Evidence

Demo code and measurements: [evidence/analyze-before-you-swap.md](../evidence/analyze-before-you-swap.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: ANALYZE](https://www.postgresql.org/docs/current/sql-analyze.html)
- [PostgreSQL documentation: The Autovacuum Daemon (analyze)](https://www.postgresql.org/docs/current/routine-vacuuming.html#VACUUM-FOR-STATISTICS)
- [PostgreSQL documentation: pg_class](https://www.postgresql.org/docs/current/catalog-pg-class.html)
