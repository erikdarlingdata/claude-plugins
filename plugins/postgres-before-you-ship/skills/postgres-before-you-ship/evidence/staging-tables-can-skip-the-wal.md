# Staging tables can skip the WAL: evidence

The card: [Staging tables can skip the WAL](../cards/staging-tables-can-skip-the-wal.md)

A logged table and an unlogged one:

```sql
CREATE TABLE
    public.stage_logged
(
    id integer NOT NULL,
    customer_id integer NOT NULL,
    amount numeric(19, 2) NOT NULL,
    notes char(50) NOT NULL
);

CREATE UNLOGGED TABLE
    public.stage_unlogged
(
    id integer NOT NULL,
    customer_id integer NOT NULL,
    amount numeric(19, 2) NOT NULL,
    notes char(50) NOT NULL
);
```

Load each one, and measure the WAL it wrote. `\gset` is a psql command that saves a query's result in a psql variable, here the WAL position before the load:

```sql
SELECT
    PG_CURRENT_WAL_LSN() AS before_load
\gset

INSERT INTO
    public.stage_logged
SELECT
    g.i,
    g.i % 1000,
    g.i,
    'x'
FROM GENERATE_SERIES(1, 2000000) AS g(i);

SELECT
    PG_SIZE_PRETTY(PG_WAL_LSN_DIFF(PG_CURRENT_WAL_LSN(), :'before_load')) AS wal_written;

/*Repeat with public.stage_unlogged*/
```

245 MB for the logged table, and between 2 and 7 kB for the unlogged one, on **Postgres 19** and **18** alike.

Then empty them the two ways:

```sql
DELETE FROM
    public.stage_logged;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS records
FROM public.stage_logged;

TRUNCATE public.stage_unlogged;

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.stage_logged')) AS after_delete,
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.stage_unlogged')) AS after_truncate;
```

193 MB against 0 bytes. The count after the DELETE shows `dirtied=24682`: the first read after the delete marks each dead row as dead on its page, so every page gets written again.

```sql
DROP TABLE public.stage_logged, public.stage_unlogged; /*If you're following along*/
```
