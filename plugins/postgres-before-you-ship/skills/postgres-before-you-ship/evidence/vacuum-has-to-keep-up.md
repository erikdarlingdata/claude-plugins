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

## Vacuum and the indexes

Measured on **Postgres 18.7** (default settings, autovacuum off on the table, `PARALLEL 0` so parallel index workers do not hide the cost). The table has two million rows and five indexes, 22,728 heap pages and 199,548,928 bytes of indexes:

```sql
CREATE TABLE public.vc_t
(
    id integer PRIMARY KEY,
    a integer NOT NULL,
    b integer NOT NULL,
    filler char(50) NOT NULL DEFAULT 'x'
)
WITH (autovacuum_enabled = off);

INSERT INTO
    public.vc_t
(
    id,
    a,
    b
)
SELECT
    g.i,
    g.i % 1000,
    g.i % 5000
FROM GENERATE_SERIES(1, 2000000) AS g(i);

CREATE INDEX vc_t_a ON public.vc_t (a);
CREATE INDEX vc_t_b ON public.vc_t (b);
CREATE INDEX vc_t_ab ON public.vc_t (a, b, id);
CREATE INDEX vc_t_ba ON public.vc_t (b, a, id);

VACUUM (ANALYZE) public.vc_t;
```

Each trial first ran `VACUUM (INDEX_CLEANUP ON, PARALLEL 0)` to start clean, deleted rows, then ran the vacuum being measured with `\timing on`:

```sql
/*One row*/
DELETE FROM public.vc_t WHERE ctid = '(0,1)';

VACUUM (VERBOSE, PARALLEL 0) public.vc_t;

/*The same, with every index cleaned*/
DELETE FROM public.vc_t WHERE ctid = '(0,2)';

VACUUM (VERBOSE, PARALLEL 0, INDEX_CLEANUP ON) public.vc_t;
```

Three repeats each. The default vacuum printed `index scans: 0` and `index scan bypassed: 1 pages from table (0.00% of total) have 1 dead item identifiers`, and took 1.1 ms. `INDEX_CLEANUP ON` printed `index scans: 1` and `index scan needed`, listed all five indexes (5,486 + 1,789 + 1,678 + 7,703 + 7,703 = 24,359 pages), and took 56 ms. Both scanned 2 heap pages. The heap-only vacuum read nothing from the indexes.

To find where the default stops skipping, the trials deleted one row on every Nth heap page, at a different row number each time:

```sql
DELETE FROM public.vc_t
WHERE ctid IN
(
    SELECT
        ('(' || p || ',3)')::tid
    FROM GENERATE_SERIES(0, 22727, 100) AS p
);

VACUUM (VERBOSE, PARALLEL 0) public.vc_t;
```

| Pages with dead rows | Share of the table | Default vacuum | Time |
| --- | --- | --- | --- |
| 23 | 0.10% | bypassed | 1.1 ms |
| 228 | 1.00% | bypassed | 2.6 ms |
| 455 | 2.00% | index scan needed | 108 ms |
| 569 | 2.50% | index scan needed | 111 ms |
| 758 | 3.34% | index scan needed | 190 ms |
| 1,137 | 5.00% | index scan needed | 194 ms |

At 5.00%, `INDEX_CLEANUP ON` took 195 ms, the same as the default. The documentation says "very few dead tuples" and gives no number, so the 1% and 2% rows are all this test shows.

The docs only say "very few". The source is exact. These lines are in `src/backend/access/heap/vacuumlazy.c`, the same on the `REL_18_STABLE` and `REL_19_STABLE` branches:

```c
#define BYPASS_THRESHOLD_PAGES	0.02	/* i.e. 2% of rel_pages */

threshold = (double) vacrel->rel_pages * BYPASS_THRESHOLD_PAGES;
bypass = (vacrel->lpdead_item_pages < threshold &&
          TidStoreMemoryUsage(vacrel->dead_items) < 32 * 1024 * 1024);
```

Vacuum skips the indexes when fewer than 2% of the table's pages have dead rows and the dead rows' IDs take less than 32 MB of memory. That matches the table above: skipped at 1.00%, not at 2.00%. It's a constant in the code, not a setting.

## Many tables due at once

Eight tables of one million rows each (`many_1` to `many_8`, a primary key and one index, autovacuum off), a third of the rows deleted from each (333,333 dead). Then one `ALTER TABLE ... SET (autovacuum_enabled = on, autovacuum_vacuum_scale_factor = 0.02)` per table, back to back, and a poll every two seconds:

```sql
SELECT
    count(*) FILTER (WHERE a.backend_type = 'autovacuum worker') AS workers
FROM pg_stat_activity AS a;

SELECT
    count(*) AS tables_vacuumed
FROM pg_stat_user_tables AS t
WHERE t.relname LIKE 'many_%'
AND   t.last_autovacuum IS NOT NULL;
```

`autovacuum_max_workers` was 3, `autovacuum_naptime` 1 min, `autovacuum_vacuum_cost_delay` 2 ms. First worker seen at 29 seconds. First table finished at 74 seconds, the second at 113, the third at 152, when three workers were running. Five of the eight were done at 255 seconds. When the poll stopped at about 320 seconds, three tables still had 333,333 dead rows and no `last_autovacuum`. The most workers seen at once was 3.
