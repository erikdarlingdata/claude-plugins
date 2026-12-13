# Vacuum has to keep up: evidence

The card: [Vacuum has to keep up](../cards/vacuum-has-to-keep-up.md)

Which tables are waiting on vacuum, and how close each is to its threshold:

```sql
SELECT
    t.relname,
    t.n_live_tup,
    t.n_dead_tup,
    50 + 0.2 * t.n_live_tup AS default_threshold,
    t.last_autovacuum,
    t.autovacuum_count
FROM pg_stat_user_tables AS t
ORDER BY
    t.n_dead_tup DESC
LIMIT 20;
```

The threshold column assumes the server defaults: 50 rows, 20% of the table, and a check once a minute. A table with its own settings shows them in `pg_class.reloptions`. **Postgres 18** and later also cap the threshold, with `autovacuum_vacuum_max_threshold`:

```sql
SHOW autovacuum_vacuum_max_threshold;
```

The default is 100 million dead rows. To watch the threshold work, build a table of two million rows, with autovacuum switched off for that table only until the demo wants it:

```sql
CREATE TABLE
    public.vac_demo
(
    id integer PRIMARY KEY,
    n integer NOT NULL,
    filler char(100) NOT NULL DEFAULT 'x'
)
WITH
(
    autovacuum_enabled = off
);

INSERT INTO
    public.vac_demo
(
    id,
    n
)
SELECT
    g.i,
    0
FROM GENERATE_SERIES(1, 2000000) AS g(i);

VACUUM ANALYZE public.vac_demo;
```

At the defaults, vacuum wants 50 + 0.2 × 2,000,000 = 400,050 dead rows. Turn autovacuum on, update 10% of the table, which is 200,000 rows, and look 75 seconds later:

```sql
ALTER TABLE
    public.vac_demo
SET
(
    autovacuum_enabled = on
);

UPDATE
    public.vac_demo
SET n = n + 1
WHERE id % 10 = 1;

/*Autovacuum checks about once a minute*/
SELECT pg_sleep(75);

SELECT
    t.n_dead_tup,
    t.last_autovacuum
FROM pg_stat_user_tables AS t
WHERE t.relname = 'vac_demo';
```

There were still 200,000 dead rows, and `last_autovacuum` was empty. Below the threshold, nothing ran. Now a lower threshold for this one table, and another 90 seconds:

```sql
ALTER TABLE
    public.vac_demo
SET
(
    autovacuum_vacuum_scale_factor = 0.02
);

SELECT pg_sleep(90);

SELECT
    t.n_dead_tup,
    t.last_autovacuum
FROM pg_stat_user_tables AS t
WHERE t.relname = 'vac_demo';
```

Autovacuum had run: `n_dead_tup` was 0 and `last_autovacuum` had a time in it. In three runs it finished 72, 77 and 82 seconds after the change. Autovacuum only looks once a minute, and then it has to do the work.

The same change on a big table:

```sql
ALTER TABLE
    public.posts
SET
(
    autovacuum_vacuum_scale_factor = 0.02,
    autovacuum_vacuum_threshold = 1000
);
```

For posts' 3.7 million rows, that moves the trigger from about 736,000 dead rows to about 74,000. To put it back:

```sql
ALTER TABLE
    public.posts
RESET
(
    autovacuum_vacuum_scale_factor,
    autovacuum_vacuum_threshold
); /*If you're following along*/
```

For bloat that's already there, `VACUUM` makes the space reusable but rarely shrinks the file. Shrinking takes a rewrite, and [Index work on a live table](../cards/index-work-on-a-live-table.md) compares `VACUUM FULL` with **Postgres 19**'s `REPACK (CONCURRENTLY)`.

```sql
DROP TABLE public.vac_demo; /*If you're following along*/
```
