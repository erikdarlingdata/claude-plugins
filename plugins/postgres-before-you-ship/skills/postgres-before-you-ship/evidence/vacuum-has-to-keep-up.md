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

The threshold column assumes the server defaults. A table with its own settings shows them in `pg_class.reloptions`.

A lower threshold for one big table:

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
