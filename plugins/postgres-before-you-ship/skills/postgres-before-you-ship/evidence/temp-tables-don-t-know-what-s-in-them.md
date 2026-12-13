# Temp tables don't know what's in them: evidence

The card: [Temp tables don't know what's in them](../cards/temp-tables-don-t-know-what-s-in-them.md)

On the Stack Overflow 2010 database. Posts since June 2010, into a temp table:

```sql
CREATE TEMPORARY TABLE
    recent_posts
AS
SELECT
    p.id,
    p.owneruserid,
    p.score,
    p.creationdate
FROM public.posts AS p
WHERE p.creationdate >= CAST('2010-06-01' AS timestamp);

SELECT
    c.relpages,
    c.reltuples,
    pg_size_pretty(pg_relation_size(c.oid)) AS size
FROM pg_class AS c
WHERE c.oid = CAST('recent_posts' AS regclass);

SHOW temp_buffers;
```

1,355,048 rows, about 1.4 million, in 8,640 pages that came to 68 MB. `reltuples` says -1: never analyzed. `temp_buffers` says 8 MB, its default, so the table is much bigger than the memory area that holds it. The comments table has 3.35 million rows. Comments on the well-scored posts:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS comments
FROM recent_posts AS rp
JOIN public.comments AS c
  ON c.postid = rp.id
WHERE rp.score >= 100;

ANALYZE recent_posts;

SHOW default_statistics_target;
```

The Seq Scan on `recent_posts` estimated 489,600 rows: 1.47 million from the table's size, times a third for the range, and 12,548 came out. The plan sorted them and ran a Merge Join against an index-only scan of every comment, 152,000 buffers, in 460 to 670 ms on **Postgres 19** and 660 ms to 2 seconds on **Postgres 18**. Run the same `EXPLAIN` again after the `ANALYZE`: an estimate of 12,042, a Nested Loop into `comments_postid_creationdate`, 38,000 buffers, and 80 to 110 ms on both versions (about 80 ms on **Postgres 19** and 100 to 110 ms on **Postgres 18**), for the same 12,939 comments.

With `\timing` on, the `ANALYZE` took 100 to 150 ms for the 1.4 million rows. It samples 300 rows for each point of the statistics target, and the default target is 100, so it reads at most 30,000 rows no matter how big the table gets.

The buffers line also says `local read=8640`. That's the temp table, read through `temp_buffers` instead of shared buffers.

The backfire's comparison, with every row joined:

```sql
/*Temp table: no parallel workers*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    rp.owneruserid,
    COUNT(*) AS comments
FROM recent_posts AS rp
JOIN public.comments AS c
  ON c.postid = rp.id
GROUP BY
    rp.owneruserid
ORDER BY
    comments DESC
LIMIT 10;

/*The same rows in an unlogged table*/
CREATE UNLOGGED TABLE
    public.recent_posts_unlogged
AS
SELECT
    rp.*
FROM recent_posts AS rp;

ANALYZE public.recent_posts_unlogged;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    rp.owneruserid,
    COUNT(*) AS comments
FROM public.recent_posts_unlogged AS rp
JOIN public.comments AS c
  ON c.postid = rp.id
GROUP BY
    rp.owneruserid
ORDER BY
    comments DESC
LIMIT 10;

DROP TABLE public.recent_posts_unlogged;
```

The first plan has no Gather: one Hash Join in the leader, 1.5 to 2 seconds. The second has a Gather over a Parallel Hash Join and a Parallel Seq Scan of the unlogged table, 1 to 1.2 seconds. The temp table is 68 MB and `temp_buffers` is 8 MB, so each scan of it reads from the operating system again.

An unlogged table isn't private, though. Every session sees it, so code that uses one needs its own names and its own cleanup, and a crash empties it.

To see what temp table churn leaves behind, run this pair of statements 10,000 times in a scratch database, each statement on its own (a script file for `pgbench -n -t 10000 -f`):

```sql
CREATE TEMPORARY TABLE
    churn
(
    a integer PRIMARY KEY,
    b integer,
    c timestamp
);

DROP TABLE churn;
```

Then check the size of `pg_attribute` and the catalogs' dead rows:

```sql
SELECT
    pg_size_pretty(pg_relation_size('pg_attribute')) AS size;

SELECT
    s.relname,
    s.n_dead_tup,
    s.last_autovacuum
FROM pg_stat_sys_tables AS s
WHERE s.relname IN ('pg_class', 'pg_attribute', 'pg_type');
```

`pg_attribute` started at 536 kB and ended at 4.2 MB. After the 10,000 cycles, run one statement at a time, the second query showed 100,000 dead rows in `pg_attribute` and 20,000 each in `pg_class` and `pg_type`. Run them in one transaction instead, and it fails partway with `out of shared memory`, because each dropped table keeps its lock until the transaction ends.

```sql
DROP TABLE recent_posts; /*If you're following along*/
```
