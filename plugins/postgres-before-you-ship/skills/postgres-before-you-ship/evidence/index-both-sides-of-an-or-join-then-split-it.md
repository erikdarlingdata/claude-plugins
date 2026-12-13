# Index both sides of an OR join, then split it: evidence

The card: [Index both sides of an OR join, then split it](../cards/index-both-sides-of-an-or-join-then-split-it.md)

On the Stack Overflow 2010 database. Posts have an owner and a last editor: 2.4 million were never edited, and 601,690 were last edited by their owner. `owneruserid` has an index, and `lasteditoruserid` needs one:

```sql
CREATE INDEX
    posts_lasteditoruserid
ON public.posts
    (lasteditoruserid);

ANALYZE public.posts;
```

Posts that users 1 to 1,000 own or last edited:

```sql
/*OR in the join*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.users AS u
JOIN public.posts AS p
  ON u.id = p.owneruserid
  OR u.id = p.lasteditoruserid
WHERE u.id BETWEEN 1 AND 1000;

/*One seek per column, glued back together*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.users AS u
CROSS JOIN LATERAL
(
    SELECT
        p.id
    FROM public.posts AS p
    WHERE p.owneruserid = u.id

    UNION ALL

    SELECT
        p.id
    FROM public.posts AS p
    WHERE p.lasteditoruserid = u.id
    AND   p.owneruserid IS DISTINCT FROM u.id
) AS x
WHERE u.id BETWEEN 1 AND 1000;
```

On **Postgres 19**, the `OR` got a Nested Loop over the 749 users that exist in that range, with a BitmapOr of both indexes for each one: 79,581 buffers and 415 to 462 ms. The split ran two plain index scans per user: 28,547 buffers and 106 to 110 ms, and both counted 71,432 posts. That's about 440 ms for the `OR` against about 108 ms for the split. **Postgres 18** planned them the same way.

Join all 298,611 users, and the picture changes:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    u.id,
    MAX(p.score) AS max_score
FROM public.users AS u
JOIN public.posts AS p
  ON u.id = p.owneruserid
  OR u.id = p.lasteditoruserid
GROUP BY
    u.id;
```

Postgres scanned the posts once and looked each one up in `users` with `Index Cond: (id = ANY (ARRAY[p.owneruserid, p.lasteditoruserid]))`: about 4 seconds. Two hash joins glued together with `UNION ALL` took the same. That rewrite of the `OR` is new in **Postgres 18**. On **17**, the same join gets a BitmapOr of two primary key lookups per post.

The risk and backfire rows' counts, for users 1 to 1,000:

```sql
SELECT
(
    SELECT
        COUNT(*)
    FROM public.users AS u
    JOIN public.posts AS p
      ON p.owneruserid = u.id
    WHERE u.id BETWEEN 1 AND 1000
) +
(
    SELECT
        COUNT(*)
    FROM public.users AS u
    JOIN public.posts AS p
      ON p.lasteditoruserid = u.id
    WHERE u.id BETWEEN 1 AND 1000
) AS naive_union_all;

SELECT
(
    SELECT
        COUNT(*)
    FROM public.users AS u
    JOIN public.posts AS p
      ON p.owneruserid = u.id
    WHERE u.id BETWEEN 1 AND 1000
    AND   p.lasteditoruserid <> u.id
) +
(
    SELECT
        COUNT(*)
    FROM public.users AS u
    JOIN public.posts AS p
      ON p.lasteditoruserid = u.id
    WHERE u.id BETWEEN 1 AND 1000
) AS nullable_rule;
```

81,389 and 31,817, against the right answer of 71,432.

Last, the same 1,000 users with no index on `lasteditoruserid`:

```sql
DROP INDEX public.posts_lasteditoruserid;

ANALYZE public.posts;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.users AS u
JOIN public.posts AS p
  ON u.id = p.owneruserid
  OR u.id = p.lasteditoruserid
WHERE u.id BETWEEN 1 AND 1000;
```

The `OR` join switched to the `= ANY` plan, one scan of the posts, in about 2 seconds (2.0 to 2.2). The split version's second half had no index to seek, so it became a Seq Scan inside the loop, reading all 3.68 million posts for each user, and it hit a 10-minute timeout.
