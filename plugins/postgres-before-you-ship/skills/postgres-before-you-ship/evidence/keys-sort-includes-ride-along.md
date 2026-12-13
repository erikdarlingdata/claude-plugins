# Keys sort. Includes ride along.: evidence

The card: [Keys sort. Includes ride along.](../cards/keys-sort-includes-ride-along.md)

On the Stack Overflow 2010 database. A user's 20 best posts, first from an index with `score` and `creationdate` only included:

```sql
CREATE INDEX
    posts_owner_incl
ON public.posts
    (owneruserid)
INCLUDE
    (score, creationdate);

VACUUM public.posts;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    p.owneruserid,
    p.score,
    p.creationdate
FROM public.posts AS p
WHERE p.owneruserid = 22656
ORDER BY
    p.score DESC
LIMIT 20;

DROP INDEX public.posts_owner_incl;
```

An Index Only Scan that read all 11,303 of the user's entries, then a top-N sort that kept 20, in 2 to 2.6 ms. Now the same query with `score` as a key:

```sql
CREATE INDEX
    posts_owner_score
ON public.posts
    (owneruserid, score)
INCLUDE
    (creationdate);

VACUUM public.posts;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    p.owneruserid,
    p.score,
    p.creationdate
FROM public.posts AS p
WHERE p.owneruserid = 22656
ORDER BY
    p.score DESC
LIMIT 20;
```

An Index Only Scan Backward, `Heap Fetches: 0`, no Sort node, 20 entries read in 17 buffers and under 0.06 ms. Select `p.id` as well, and the index no longer covers the query: in the test, Postgres switched to walking another index by score and checking each row's owner, 2,500 buffers.

The visibility map, by way of an update that changes nothing, rolled back. The rolled-back row versions are on pages vacuum hasn't marked yet, so the index-only scan has to check the table:

```sql
BEGIN;

UPDATE
    public.posts
SET
    lastactivitydate = lastactivitydate
WHERE owneruserid = 22656;

ROLLBACK;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(p.score) AS posts
FROM public.posts AS p
WHERE p.owneruserid = 22656;

VACUUM (ANALYZE) public.posts;

/*Run the EXPLAIN again*/
```

The first count made 18,900 to 21,800 heap fetches (20,132 on **Postgres 19** and 21,765 on **Postgres 18**) and took about 200 ms. After the `VACUUM` it made 0 heap fetches and took 2.5 ms. Every updated row is a new row version on a page vacuum hasn't marked yet, so the index-only scan checks the table for each one, until autovacuum gets there. On a table that changes constantly, index-only scans are only as good as how recently it ran.

Put the columns the wrong way round, with `score` ahead of the equality column:

```sql
DROP INDEX public.posts_owner_score;

CREATE INDEX
    posts_score_owner
ON public.posts
    (score, owneruserid)
INCLUDE
    (creationdate);

VACUUM public.posts;

SELECT
    COUNT(*) AS posts
FROM public.posts AS p;
```

That counted 3.7 million posts. With plain index scans and bitmap scans turned off for the test, so the query had to choose between this index and the table, and looking for a user with 5 posts:

```sql
BEGIN;

SET LOCAL enable_indexscan = off;
SET LOCAL enable_bitmapscan = off;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    p.owneruserid,
    p.score,
    p.creationdate
FROM public.posts AS p
WHERE p.owneruserid = 200006
ORDER BY
    p.score DESC
LIMIT 20;

ROLLBACK;
```

A Parallel Seq Scan of all 3.7 million posts to find the 5, in 1.2 seconds.

```sql
DROP INDEX public.posts_score_owner; /*If you're following along*/
```
