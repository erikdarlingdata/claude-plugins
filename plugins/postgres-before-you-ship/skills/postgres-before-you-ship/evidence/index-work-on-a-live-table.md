# Index work on a live table: evidence

The card: [Index work on a live table](../cards/index-work-on-a-live-table.md)

Finding invalid indexes left by builds that failed:

```sql
SELECT
    CAST(i.indexrelid AS regclass) AS index_name,
    CAST(i.indrelid AS regclass) AS table_name
FROM pg_index AS i
WHERE NOT i.indisvalid;
```

Building, rebuilding, and dropping without blocking writes:

```sql
CREATE INDEX CONCURRENTLY
    posts_creationdate
ON public.posts
    (creationdate);

REINDEX INDEX CONCURRENTLY public.posts_creationdate;

DROP INDEX CONCURRENTLY public.posts_creationdate;
```

Each one runs as its own statement, outside `BEGIN`. A build that's waiting shows up in `pg_stat_progress_create_index`, and the phase says what it's waiting for. Builds go faster with more `maintenance_work_mem` and `max_parallel_maintenance_workers`, set for the session that runs them.

And on **Postgres 19**, for a table that's grown full of dead space:

```sql
REPACK (CONCURRENTLY) public.badges;
```

To see what each one costs a writer, the test built a table of its own with three million rows:

```sql
CREATE TABLE public.live_demo
(
    id integer PRIMARY KEY,
    customer_id integer NOT NULL,
    amount numeric(19, 2) NOT NULL,
    notes char(100) NOT NULL DEFAULT 'x'
);

INSERT INTO
    public.live_demo
(
    id,
    customer_id,
    amount
)
SELECT
    g.i,
    g.i % 50000,
    g.i
FROM GENERATE_SERIES(1, 3000000) AS g(i);

VACUUM (ANALYZE) public.live_demo;
```

One session played the writer, updating one row every 50 ms, with `\timing` on so each update reports its wait. A second session ran the build while that went on:

```sql
/*Session 1*/
UPDATE public.live_demo
SET amount = amount + 1
WHERE id = 1; \watch 0.05
```

```sql
/*Session 2*/
CREATE INDEX
    live_demo_customer
ON public.live_demo
    (customer_id);

DROP INDEX public.live_demo_customer;

CREATE INDEX CONCURRENTLY
    live_demo_customer
ON public.live_demo
    (customer_id);

DROP INDEX public.live_demo_customer;
```

The plain build took 1.4 to 1.5 seconds, and the writer's longest wait was 1.1 to 1.2 seconds. The concurrent build took 2.4 to 3.1 seconds, and the writer's longest wait stayed under 170 ms.

For the bloat test, the same table had half its rows updated, which left it at 639 MB:

```sql
UPDATE public.live_demo
SET amount = amount + 1
WHERE id <= 1500000;

SELECT
    pg_size_pretty(pg_table_size('public.live_demo')) AS table_size;
```

With the writer running again, `VACUUM FULL` shrank it to 426 MB in 6.2 seconds, and the writer was blocked for 6 seconds:

```sql
VACUUM FULL public.live_demo;
```

After rebuilding the table and repeating the update to get back to 639 MB, **Postgres 19** ran `REPACK (CONCURRENTLY)` against the same writer. It also ended at 426 MB, in 8.1 seconds, and the writer's longest wait stayed under half a second:

```sql
REPACK (CONCURRENTLY) public.live_demo;
```

```sql
DROP TABLE public.live_demo; /*If you're following along*/
```

**Postgres 18** doesn't have `REPACK`, and rejects it as a syntax error.
