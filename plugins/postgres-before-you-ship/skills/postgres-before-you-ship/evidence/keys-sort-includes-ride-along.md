# Keys sort. Includes ride along.: evidence

The card: [Keys sort. Includes ride along.](../cards/keys-sort-includes-ride-along.md)

On the Stack Overflow 2010 database. A user's 20 best posts:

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

An Index Only Scan Backward, `Heap Fetches: 0`, no Sort node. Select `p.id` as well, and the index no longer covers the query: in the test, Postgres switched to walking another index by score and checking each row's owner, 2,500 buffers.

The visibility map, by way of an update that changes nothing:

```sql
UPDATE
    public.posts
SET
    lastactivitydate = lastactivitydate
WHERE owneruserid = 22656;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(p.score) AS posts
FROM public.posts AS p
WHERE p.owneruserid = 22656;

VACUUM public.posts;

/*Run the EXPLAIN again*/
```

Every updated row is a new row version on a page vacuum hasn't marked yet, so the index-only scan checks the table for each one, until autovacuum gets there. On a table that changes constantly, index-only scans are only as good as how recently it ran.

```sql
DROP INDEX public.posts_owner_score; /*If you're following along*/
```
