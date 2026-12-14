# Analyze before you swap: evidence

The card: [Analyze before you swap](../cards/analyze-before-you-swap.md)

Measured on **Postgres 18.7**, default settings, one pass of the script below. The machine has 32 cores, so the plans use parallel workers. Compare the timings to each other, not to yours.

A million-row table of customers to join to:

```sql
CREATE TABLE public.ld_customers
(
    id integer PRIMARY KEY,
    region integer NOT NULL,
    filler char(100) NOT NULL DEFAULT 'x'
);

INSERT INTO
    public.ld_customers
(
    id,
    region
)
SELECT
    g.i,
    g.i % 20
FROM GENERATE_SERIES(1, 1000000) AS g(i);

VACUUM (ANALYZE) public.ld_customers;
```

The new table, loaded as a swap job does, with 90% of the rows `open`:

```sql
CREATE TABLE public.ld_new AS
SELECT
    g.i AS id,
    CAST((CAST(g.i AS bigint) * 7919) % 1000000 + 1 AS integer) AS customer_id,
    CASE WHEN g.i % 10 = 0 THEN 'done' ELSE 'open' END AS status,
    CAST(g.i % 1000 AS numeric(19, 2)) AS amount
FROM GENERATE_SERIES(1, 2000000) AS g(i);
```

The load took 2.1 seconds. What the catalog knows about it right away:

```sql
SELECT
    c.reltuples,
    c.relpages,
    (SELECT count(*) FROM pg_stats AS s WHERE s.tablename = 'ld_new') AS stats_rows,
    t.last_analyze,
    t.last_autoanalyze
FROM pg_class AS c
JOIN pg_stat_user_tables AS t
  ON t.relid = c.oid
WHERE c.relname = 'ld_new';
```

`reltuples` was `-1`, `relpages` 0, `stats_rows` 0, and both timestamps were empty. The query, three runs:

```sql
EXPLAIN (ANALYZE)
SELECT
    count(*),
    sum(c.region)
FROM public.ld_new AS n
JOIN public.ld_customers AS c
  ON c.id = n.customer_id
WHERE n.status = 'open';
```

Each run showed `Parallel Seq Scan on ld_new n (cost=0.00..18933.33 rows=2453 ...) (actual ... rows=600000.00 loops=3)` feeding a `Nested Loop` with an `Index Scan using ld_customers_pkey` run 1,800,000 times. Execution time: 4,148, 4,134 and 4,086 ms. An earlier pass of the same script gave 4,181, 4,179 and 4,143 ms.

```sql
ANALYZE public.ld_new;
```

That took 55 ms (62 ms on the earlier pass). `reltuples` became 2e+06, `relpages` 12,800 and `stats_rows` 4, one for each column. The same query then showed `Parallel Seq Scan on ld_new n (cost=0.00..23216.67 rows=750111 ...)` under a `Parallel Hash Join`, and took 369, 412 and 369 ms (earlier pass: 399, 413 and 382 ms).

The swap, with the statistics before it:

```sql
CREATE TABLE public.ld_live AS SELECT * FROM public.ld_new;
ANALYZE public.ld_live;

CREATE TABLE public.ld_fresh AS
SELECT id, customer_id, status, amount FROM public.ld_new;
ANALYZE public.ld_fresh;

BEGIN;
ALTER TABLE public.ld_live RENAME TO ld_old;
ALTER TABLE public.ld_fresh RENAME TO ld_live;
COMMIT;

SELECT
    s.tablename,
    count(*) AS stats_rows
FROM pg_stats AS s
WHERE s.tablename IN ('ld_live', 'ld_old', 'ld_fresh')
GROUP BY s.tablename
ORDER BY 1;
```

`ld_live` and `ld_old` each had 4 rows of statistics, and `ld_fresh` no longer existed.

How long autovacuum took to analyze a loaded table, with `autovacuum_naptime` 1 min, `autovacuum_analyze_threshold` 50 and `autovacuum_analyze_scale_factor` 0.1. The script loaded a two-million-row table and checked `last_autoanalyze` every five seconds:

```sql
CREATE TABLE public.au_t AS
SELECT
    g.i AS id,
    g.i % 10 AS status
FROM GENERATE_SERIES(1, 2000000) AS g(i);

SELECT
    t.last_autoanalyze IS NOT NULL AS analyzed
FROM pg_stat_user_tables AS t
WHERE t.relname = 'au_t';
```

It was analyzed 81 seconds after the load. In the earlier pass, a table loaded the same way showed no `last_autoanalyze` after 102 seconds, when the script stopped looking.

```sql
DROP TABLE public.ld_new, public.ld_live, public.ld_old, public.ld_customers, public.au_t; /*If you're following along*/
```

The card gives seconds where this file gives milliseconds: 4,086 to 4,148 ms is 4.09 to 4.15 seconds, and 369 to 412 ms is 0.37 to 0.41 seconds.
