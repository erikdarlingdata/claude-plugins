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

Each run showed `Parallel Seq Scan on ld_new n (cost=0.00..18933.33 rows=2453 ...) (actual ... rows=600000.00 loops=3)` feeding a `Nested Loop` with an `Index Scan using ld_customers_pkey` run 1,800,000 times. That is 600,000 rows in each of three processes, the leader and two workers, against an estimate of 2,453. Execution time: 4,148, 4,134 and 4,086 ms. An earlier pass of the same script gave 4,181, 4,179 and 4,143 ms.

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

## What the rename leaves behind

Run on **Postgres 19.0** and **18.7**, with the same results on both. A table with a primary key, a foreign key, a default, an index, a grant, a view on it, and another table's foreign key pointing at it:

```sql
CREATE ROLE swap_reader;

CREATE TABLE public.customers
(
    id integer PRIMARY KEY
);

INSERT INTO
    public.customers
SELECT
    g.i
FROM GENERATE_SERIES(1, 10) AS g(i);

CREATE TABLE public.orders
(
    id integer PRIMARY KEY,
    customer_id integer NOT NULL REFERENCES public.customers (id),
    status text NOT NULL DEFAULT 'open'
);

CREATE INDEX orders_customer_id ON public.orders (customer_id);

CREATE TABLE public.order_lines
(
    id integer PRIMARY KEY,
    order_id integer NOT NULL REFERENCES public.orders (id)
);

GRANT SELECT ON public.orders TO swap_reader;

INSERT INTO
    public.orders
(
    id,
    customer_id
)
SELECT
    g.i,
    1 + g.i % 10
FROM GENERATE_SERIES(1, 1000) AS g(i);

CREATE VIEW public.open_orders AS
SELECT
    o.id,
    o.customer_id
FROM public.orders AS o
WHERE o.status = 'open';
```

Then a 500-row copy, analyzed and swapped in:

```sql
CREATE TABLE public.orders_new AS
SELECT
    o.id,
    o.customer_id,
    o.status
FROM public.orders AS o
WHERE o.id <= 500;

ANALYZE public.orders_new;

BEGIN;
ALTER TABLE public.orders RENAME TO orders_old;
ALTER TABLE public.orders_new RENAME TO orders;
COMMIT;
```

And a look at what points where:

```sql
SELECT
    (SELECT COUNT(*) FROM public.orders) AS orders_rows,
    (SELECT COUNT(*) FROM public.open_orders) AS view_rows;

SELECT
    PG_GET_VIEWDEF('public.open_orders'::regclass, true) AS view_definition;

SELECT
    c.conname,
    c.conrelid::regclass AS on_table,
    c.confrelid::regclass AS points_at
FROM pg_constraint AS c
WHERE c.contype = 'f'
ORDER BY
    c.conname;

SELECT
    i.tablename,
    i.indexname
FROM pg_indexes AS i
WHERE i.schemaname = 'public'
AND   i.tablename IN ('orders', 'orders_old')
ORDER BY
    i.tablename,
    i.indexname;

SELECT
    HAS_TABLE_PRIVILEGE('swap_reader', 'public.orders', 'SELECT') AS can_read_orders,
    HAS_TABLE_PRIVILEGE('swap_reader', 'public.orders_old', 'SELECT') AS can_read_orders_old;
```

The new `orders` had 500 rows, and the view still returned 1,000. Its definition now read `FROM orders_old o`. The foreign key on `order_lines` pointed at `orders_old`. Both indexes, `orders_pkey` and `orders_customer_id`, were on `orders_old`, and the new `orders` had none. It had no constraints, no `NOT NULL` columns and no default either. `swap_reader` could read `orders_old` and could not read `orders`.

```sql
DROP VIEW public.open_orders;
DROP TABLE public.order_lines, public.orders, public.orders_old, public.customers;
DROP ROLE swap_reader; /*If you're following along*/
```

The card gives seconds where this file gives milliseconds: 4,086 to 4,148 ms is 4.09 to 4.15 seconds, and 369 to 412 ms is 0.37 to 0.41 seconds.
