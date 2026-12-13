# Materialized views are a snapshot: evidence

The card: [Materialized views are a snapshot](../cards/materialized-views-are-a-snapshot.md)

On the Stack Overflow 2010 database, the top 10 users by total score, straight from posts. It's one aggregate over 3.7 million posts:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    p.owneruserid,
    COUNT(*) AS posts,
    SUM(p.score) AS score
FROM public.posts AS p
WHERE p.owneruserid IS NOT NULL
GROUP BY
    p.owneruserid
ORDER BY
    score DESC
LIMIT 10;
```

A Parallel Seq Scan on posts that read 355,000 buffers and took 2.7 to 3.4 seconds.

The same answer from a materialized view:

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

An Index Scan Backward on `user_post_totals_score`, 10 rows, 13 buffers and 0.05 ms. Then the refresh that doesn't block readers, from a scheduled job:

```sql
REFRESH MATERIALIZED VIEW CONCURRENTLY public.user_post_totals;
```

It builds the new result next to the old one, compares them through the unique index, and applies only the differences, which is why it's slower than a plain refresh and why it needs that index. With `\timing` on, it took 3.4 to 3.7 seconds. The plain version took 2 to 2.2 seconds:

```sql
REFRESH MATERIALIZED VIEW public.user_post_totals;
```

The view only knows what was true at the last refresh. With `\timing` on, add a post for user 22656 inside a transaction, and compare the table with the view:

```sql
BEGIN;

INSERT INTO
    public.posts
(
    id,
    posttypeid,
    creationdate,
    score,
    owneruserid
)
VALUES
(
    90000001,
    2,
    NOW(),
    5,
    22656
);

SELECT
    COUNT(*) AS posts_in_table
FROM public.posts AS p
WHERE p.owneruserid = 22656;

SELECT
    t.posts AS posts_in_view
FROM public.user_post_totals AS t
WHERE t.owneruserid = 22656;

ROLLBACK;

VACUUM (ANALYZE) public.posts;
```

The table said 11,304 posts and the view still said 11,303. A committed insert gave the same answer, until the next refresh.

Now a plain refresh against a reader. Start the refresh first:

```sql
/*Session 1*/
REFRESH MATERIALIZED VIEW public.user_post_totals;
```

While it runs, with `\timing` on, read one row from the view:

```sql
/*Session 2*/
SELECT
    t.posts
FROM public.user_post_totals AS t
WHERE t.owneruserid = 22656;
```

The read waited 1.2 seconds, until the refresh finished. Run the same two sessions again with `REFRESH MATERIALIZED VIEW CONCURRENTLY` in session 1, and the read took 1 ms.

A concurrent refresh on a view without a unique index refuses to start: `cannot refresh materialized view ... concurrently`.

```sql
DROP MATERIALIZED VIEW public.user_post_totals; /*If you're following along*/
```
