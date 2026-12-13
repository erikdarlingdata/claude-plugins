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

The 6,303 posts from that day took 21 buffers and about 1 ms with the index that leads with `creationdate`. With `creationdate` second behind `posttypeid`, skip scan needed 5 searches and 54 buffers. Behind `owneruserid`, it needed 1,206 searches and about 15,000 buffers, 63 to 135 ms, and the planner chose it anyway, with no setting changed.

The two-range version, with the two possible key orders:

```sql
CREATE INDEX
    posts_created_score
ON public.posts
    (creationdate, score);

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.score >= 50
AND   p.creationdate >= CAST('2010-06-01' AS timestamp)
AND   p.creationdate < CAST('2010-07-01' AS timestamp);

DROP INDEX public.posts_created_score;

CREATE INDEX
    posts_score_created
ON public.posts
    (score, creationdate);

/*Run the EXPLAIN again*/

DROP INDEX public.posts_score_created; /*If you're following along*/
```

With `(creationdate, score)` the scan searched once and read all of June's entries, in 680 buffers, to keep 3,421 posts. With `(score, creationdate)` it skip-scanned 88 distinct scores, in 1,026 buffers.

To see which filter narrows more before choosing, count them:

```sql
SELECT
    COUNT(*) FILTER (WHERE p.score >= 50) AS score_50,
    COUNT(*) FILTER
    (
        WHERE p.creationdate >= CAST('2010-06-01' AS timestamp)
        AND   p.creationdate < CAST('2010-07-01' AS timestamp)
    ) AS june,
    COUNT(*) FILTER
    (
        WHERE p.score >= 50
        AND   p.creationdate >= CAST('2010-06-01' AS timestamp)
        AND   p.creationdate < CAST('2010-07-01' AS timestamp)
    ) AS both_filters
FROM public.posts AS p;
```

98,539 posts have a score of 50 or more, 171,841 are from June, and 3,421 are both.
