# Big append-only tables want BRIN: evidence

The card: [Big append-only tables want BRIN](../cards/big-append-only-tables-want-brin.md)

On the Stack Overflow 2010 database. First, whether the table's order follows the column:

```sql
SELECT
    s.attname,
    s.correlation
FROM pg_stats AS s
WHERE s.schemaname = 'public'
AND   s.tablename = 'posts'
AND   s.attname IN ('creationdate', 'lastactivitydate');
```

Rounded to three places, it came back 1.000 for `creationdate` and 0.62 for `lastactivitydate` (0.63 on some runs). The table is in `creationdate` order and only roughly in `lastactivitydate` order.

With no index, counting one month of posts is a Parallel Seq Scan:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts,
    SUM(p.score) AS score
FROM public.posts AS p
WHERE p.creationdate >= CAST('2010-06-01' AS timestamp)
AND   p.creationdate < CAST('2010-07-01' AS timestamp);
```

It read 355,000 buffers (349,000 to 355,000 across runs and versions) in 0.8 to 2.2 seconds. Then the BRIN index and the same query:

```sql
CREATE INDEX
    posts_creationdate_brin
ON public.posts
USING brin
    (creationdate);

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts,
    SUM(p.score) AS score
FROM public.posts AS p
WHERE p.creationdate >= CAST('2010-06-01' AS timestamp)
AND   p.creationdate < CAST('2010-07-01' AS timestamp);

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.posts_creationdate_brin')) AS brin_size;
```

The plan is a Bitmap Index Scan on the BRIN index, which returned about 280,000 candidate rows from whole page ranges, under a Parallel Bitmap Heap Scan whose `Heap Blocks` are all `lossy`. The recheck threw away about 39,000 rows per process to keep the 171,841 posts from June, and **Postgres 18** planned it the same way. The query read 28,000 buffers and took 116 to 150 ms. The index was 112 kB. Each range summarizes 128 pages, the default `pages_per_range`.

The same query with a B-tree instead:

```sql
DROP INDEX public.posts_creationdate_brin;

CREATE INDEX
    posts_creationdate_btree
ON public.posts
    (creationdate);

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts,
    SUM(p.score) AS score
FROM public.posts AS p
WHERE p.creationdate >= CAST('2010-06-01' AS timestamp)
AND   p.creationdate < CAST('2010-07-01' AS timestamp);

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.posts_creationdate_btree')) AS btree_size;
```

That was a Parallel Index Scan that read 19,500 buffers in 68 to 101 ms. The B-tree was 79 MB, about 700 times the size of the BRIN index (79 MB over 112 kB).

Now a column that doesn't follow the table's order. A BRIN index on `lastactivitydate`, with the planner left to choose:

```sql
DROP INDEX public.posts_creationdate_btree;

CREATE INDEX
    posts_lastactivity_brin
ON public.posts
USING brin
    (lastactivitydate);

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.lastactivitydate >= CAST('2010-06-01' AS timestamp)
AND   p.lastactivitydate < CAST('2010-07-01' AS timestamp);
```

The planner still chose the BRIN index. The Bitmap Index Scan returned about 2.4 million candidate rows, the recheck threw away about 786,000 rows per process to find 140,000 (139,898), and the scan read 240,000 buffers in 750 to 930 ms, not far off the Seq Scan.

```sql
DROP INDEX public.posts_lastactivity_brin; /*If you're following along*/
```
