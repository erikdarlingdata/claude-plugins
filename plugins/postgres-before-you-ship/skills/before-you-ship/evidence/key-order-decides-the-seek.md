# Key order decides the seek: evidence

The card: [Key order decides the seek](../cards/key-order-decides-the-seek.md)

On the Stack Overflow 2010 database. One day of posts, with three indexes to try, one at a time:

```sql
CREATE INDEX
    posts_type_created
ON public.posts
    (posttypeid, creationdate);

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.creationdate >= CAST('2010-06-01' AS timestamp)
AND   p.creationdate < CAST('2010-06-02' AS timestamp);

DROP INDEX public.posts_type_created;

/*Swap in (owneruserid, creationdate), then (creationdate)*/
```

Every plan is an Index Only Scan, and the line that tells them apart is `Index Searches`, which `EXPLAIN (ANALYZE)` shows on **Postgres 18** and later: 5 for the five post types, 1,206 for the owners, and 1 when the date leads. Results were the same on **Postgres 19** and **18**.

The two-range version:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.score >= 50
AND   p.creationdate >= CAST('2010-06-01' AS timestamp)
AND   p.creationdate < CAST('2010-07-01' AS timestamp);
```

To see which filter narrows more before choosing, count them:

```sql
SELECT
    COUNT(*) FILTER (WHERE p.score >= 50) AS score_50,
    COUNT(*) FILTER
    (
        WHERE p.creationdate >= CAST('2010-06-01' AS timestamp)
        AND   p.creationdate < CAST('2010-07-01' AS timestamp)
    ) AS june
FROM public.posts AS p;
```

98,539 posts have a score of 50 or more, and 171,841 are from June.
