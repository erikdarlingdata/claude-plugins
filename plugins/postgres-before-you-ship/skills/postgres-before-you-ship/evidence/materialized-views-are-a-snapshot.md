# Materialized views are a snapshot: evidence

The card: [Materialized views are a snapshot](../cards/materialized-views-are-a-snapshot.md)

On the Stack Overflow 2010 database:

```sql
CREATE MATERIALIZED VIEW
    public.user_post_totals
AS
SELECT
    p.owneruserid,
    COUNT(*) AS posts,
    SUM(p.score) AS score
FROM public.posts AS p
WHERE p.owneruserid IS NOT NULL
GROUP BY
    p.owneruserid;

/*Required for REFRESH ... CONCURRENTLY*/
CREATE UNIQUE INDEX
    user_post_totals_owner
ON public.user_post_totals
    (owneruserid);

CREATE INDEX
    user_post_totals_score
ON public.user_post_totals
    (score);

ANALYZE public.user_post_totals;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    t.owneruserid,
    t.posts,
    t.score
FROM public.user_post_totals AS t
ORDER BY
    t.score DESC
LIMIT 10;
```

An Index Scan Backward on `user_post_totals_score`, 10 rows. Then the refresh that doesn't block readers, from a scheduled job:

```sql
REFRESH MATERIALIZED VIEW CONCURRENTLY public.user_post_totals;
```

It builds the new result next to the old one, compares them through the unique index, and applies only the differences, which is why it's slower than a plain refresh and why it needs that index.

```sql
DROP MATERIALIZED VIEW public.user_post_totals; /*If you're following along*/
```
