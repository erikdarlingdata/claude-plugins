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

## An index that bloats again after REINDEX

Measured on **Postgres 18.7** with `CREATE EXTENSION pgstattuple`. Three tables of one million rows (`fillfactor = 90`, a primary key and a B-tree on `k`, autovacuum off, built and then `REINDEX`ed), each a different churn pattern for ten rounds of 100,000 rows:

```sql
CREATE TABLE public.rb_di
(
    id integer PRIMARY KEY,
    k integer NOT NULL,
    v integer NOT NULL,
    filler char(50) NOT NULL DEFAULT 'x'
)
WITH (fillfactor = 90, autovacuum_enabled = off);

INSERT INTO
    public.rb_di
(
    id,
    k,
    v
)
SELECT
    g.i,
    (CAST(g.i AS bigint) * 7919) % 1000003,
    0
FROM GENERATE_SERIES(1, 1000000) AS g(i);

CREATE INDEX rb_di_k ON public.rb_di (k);

VACUUM (ANALYZE) public.rb_di;
REINDEX TABLE public.rb_di;
```

Round `r` from 0 to 9, on three copies of that table:

```sql
/*rb_di: delete and put the same rows back, then VACUUM*/
WITH d AS
(
    DELETE FROM public.rb_di WHERE id % 10 = 0 RETURNING *
)
INSERT INTO public.rb_di SELECT * FROM d;

VACUUM public.rb_di;

/*rb_up: change a column no index covers, then VACUUM*/
UPDATE public.rb_up SET v = v + 1 WHERE id % 10 = 0;

VACUUM public.rb_up;

/*rb_dv: delete and put the same rows back, VACUUM once after round 9*/
WITH d AS
(
    DELETE FROM public.rb_dv WHERE id % 10 = 0 RETURNING *
)
INSERT INTO public.rb_dv SELECT * FROM d;
```

The sizes and the counters after the ten rounds (`pg_stat_reset_single_table_counters` ran before round 0):

```sql
SELECT
    pg_relation_size('public.rb_dv_k') AS k_bytes,
    s.index_size,
    s.avg_leaf_density,
    s.leaf_fragmentation
FROM pgstatindex('public.rb_dv_k') AS s;

SELECT
    t.n_tup_ins,
    t.n_tup_upd,
    t.n_tup_hot_upd,
    t.n_tup_del
FROM pg_stat_user_tables AS t
WHERE t.relname = 'rb_dv';
```

| Table | Index `k` after `REINDEX` | After ten rounds | Leaf density | `n_tup_ins` / `n_tup_del` | `n_tup_upd` / HOT |
| --- | --- | --- | --- | --- | --- |
| `rb_di` (vacuum each round) | 22,487,040 bytes | 22,487,040 | 90.01 | 1,000,000 / 1,000,000 | 0 / 0 |
| `rb_up` (update, vacuum each round) | 22,487,040 | 22,487,040 | 90.01 | 0 / 0 | 1,000,000 / 975,950 |
| `rb_dv` (one vacuum at the end) | 22,487,040 | 44,941,312 | 45.14 (fragmentation 49.99) | 1,000,000 / 1,000,000 | 0 / 0 |

`REINDEX INDEX public.rb_dv_k` took 314 ms and put it back at 22,487,040 bytes and a density of 90.01. Rounded, the leaf density fell to 45% from 90%. The delete and insert counters match whether vacuum kept up or not. They point at the pattern, and the index size says whether vacuum is keeping up with it.

`pgstatindex` timings, `\timing on`, index in cache: 10.6 ms the first time and 1.8 ms the second on the 44,941,312-byte `rb_dv_k`, and 242 ms for a 428 MB index (449,249,280 bytes) on a 20 million row table, built just before:

```sql
CREATE TABLE public.pgsi_big AS SELECT g.i AS id FROM GENERATE_SERIES(1, 20000000) AS g(i);
CREATE INDEX pgsi_big_id ON public.pgsi_big (id);

SELECT index_size, avg_leaf_density FROM pgstatindex('public.pgsi_big_id');
```

Its `avg_leaf_density` was 90.04. Cold-cache timings were not measured.

The card rounds sizes the way `pg_size_pretty` does, in units of 1,048,576 bytes: 22,487,040 bytes is 21.4 MB, 44,941,312 is 42.9 MB and 449,249,280 is 428 MB. It rounds 10.6 ms to 11 ms.
