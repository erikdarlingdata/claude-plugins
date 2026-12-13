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

With `\timing` on, the logged load took about 2 seconds (1,958 to 2,051 ms) and wrote 245 MB. The unlogged load took 1.3 to 1.5 seconds and wrote almost nothing, 2 to 7 kB in one set of runs and 0 bytes in another, on **Postgres 19** and **18** alike.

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

193 MB against 0 bytes. The count after the DELETE read all 24,682 pages in 180 to 190 ms and showed `dirtied=24682`: the first read after the delete marks each dead row as dead on its page, so every page gets written again.

Then the crash. Two small tables, 1,000 rows each, committed:

```sql
CREATE TABLE
    public.crash_logged
(
    id integer NOT NULL
);

CREATE UNLOGGED TABLE
    public.crash_unlogged
(
    id integer NOT NULL
);

INSERT INTO
    public.crash_logged
SELECT
    g.i
FROM GENERATE_SERIES(1, 1000) AS g(i);

INSERT INTO
    public.crash_unlogged
SELECT
    g.i
FROM GENERATE_SERIES(1, 1000) AS g(i);
```

Then kill the server outright, with no clean shutdown, and start it again. In the test the server was a Docker container:

```sh
docker kill -s KILL postgres-test
docker start postgres-test
```

The log said `database system was not properly shut down; automatic recovery in progress`. After it came back:

```sql
SELECT
    (SELECT COUNT(*) FROM public.crash_logged) AS logged_rows,
    (SELECT COUNT(*) FROM public.crash_unlogged) AS unlogged_rows;
```

The logged table had all 1,000 rows and the unlogged one had 0.

```sql
DROP TABLE public.stage_logged, public.stage_unlogged, public.crash_logged, public.crash_unlogged; /*If you're following along*/
```
