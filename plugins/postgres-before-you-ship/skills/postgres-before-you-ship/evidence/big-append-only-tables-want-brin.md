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

Then the index and the query:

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

The plan is a Bitmap Index Scan on the BRIN index, which returned about 280,000 candidate rows from whole page ranges, under a Parallel Bitmap Heap Scan whose `Heap Blocks` are all `lossy`. The recheck threw away about 39,000 rows per process to keep the 171,841 posts from June, and **Postgres 18** planned it the same way.

```sql
DROP INDEX public.posts_creationdate_brin; /*If you're following along*/
```
