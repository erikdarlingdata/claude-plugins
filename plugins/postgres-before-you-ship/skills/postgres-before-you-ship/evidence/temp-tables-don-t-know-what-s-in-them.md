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
    c.reltuples
FROM pg_class AS c
WHERE c.oid = CAST('recent_posts' AS regclass);
```

1,355,048 rows, and `reltuples` says -1: never analyzed. Comments on the well-scored ones:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS comments
FROM recent_posts AS rp
JOIN public.comments AS c
  ON c.postid = rp.id
WHERE rp.score >= 100;

ANALYZE recent_posts;
```

The Seq Scan on `recent_posts` estimated 489,600 rows: 1.47 million from the table's size, times a third for the range, and 12,548 came out. The plan sorted them and ran a Merge Join against an index-only scan of every comment, 152,000 buffers, in 460 to 670 ms on **Postgres 19**. Run the same `EXPLAIN` again after the `ANALYZE`: an estimate of 12,042, a Nested Loop into `comments_postid_creationdate`, 38,000 buffers, and 80 ms, for the same 12,939 comments.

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

The first plan has no Gather: one Hash Join in the leader, 1.5 to 2 seconds. The second has a Gather over a Parallel Hash Join and a Parallel Seq Scan of the unlogged table, 1 to 1.2 seconds.

An unlogged table isn't private, though. Every session sees it, so code that uses one needs its own names and its own cleanup, and a crash empties it.

To see what temp table churn leaves behind, check the catalogs' dead rows:

```sql
SELECT
    s.relname,
    s.n_dead_tup,
    s.last_autovacuum
FROM pg_stat_sys_tables AS s
WHERE s.relname IN ('pg_class', 'pg_attribute', 'pg_type');
```

After the risk row's 10,000 cycles, run one statement at a time, that showed 100,000 dead rows in `pg_attribute` and 20,000 each in `pg_class` and `pg_type`. Run them in one transaction instead, and it fails partway with `out of shared memory`, because each dropped table keeps its lock until the transaction ends.
