# A Seq Scan inside a loop is an index you didn't create: evidence

The card: [A Seq Scan inside a loop is an index you didn't create](../cards/a-seq-scan-inside-a-loop-is-an-index-you-didn-t-create.md)

On the Stack Overflow 2010 database, which ships with no index on `votes.postid`. The latest vote on each of one user's posts:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    p.id,
    lv.creationdate AS last_vote
FROM public.posts AS p
CROSS JOIN LATERAL
(
    SELECT
        v.creationdate
    FROM public.votes AS v
    WHERE v.postid = p.id
    ORDER BY
        v.creationdate DESC
    LIMIT 1
) AS lv
WHERE p.owneruserid = 2;
```

User 2 has 10 posts. On **Postgres 19**, the plan is a Nested Loop with a Seq Scan of `votes` on the inner side, `loops=10`. Each loop read all 9,463,619 votes to find about nine, with `Filter: (postid = p.id)`. That's 649,931 buffers and 4 to 5.6 seconds across runs, to return 10 rows.

Asked as a plain join, the same lookup gets one scan instead of ten:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    p.id,
    COUNT(v.id) AS votes
FROM public.posts AS p
LEFT JOIN public.votes AS v
  ON v.postid = p.id
WHERE p.owneruserid = 2
GROUP BY
    p.id;
```

A Hash Right Join over a single Seq Scan of `votes`: 64,994 buffers and 850 to 940 ms. That's better, but it still reads 9.46 million rows to count 90.

The `Filter` named the key, and the `ORDER BY` named the column after it:

```sql
CREATE INDEX
    votes_postid_creationdate
ON public.votes
    (postid, creationdate);
```

With it, each loop is an Index Only Scan Backward that reads one entry. There's no Sort, because the index already holds each post's votes in date order: 47 buffers and 0.2 ms for user 2. For user 22656's 11,303 posts, it took 97 ms.

An index on `postid` alone also gets rid of the scan, with a Sort above every lookup: 0.7 ms for user 2. For user 22656, the lookups read 80,340 buffers, against 36,658 with `creationdate` in the key.

Reversing the columns is the expensive mistake:

```sql
CREATE INDEX
    votes_creationdate_postid
ON public.votes
    (creationdate, postid);
```

Skip scan, new in **Postgres 18**, can use it. It jumps through the index one `creationdate` at a time, looking for each `postid`: 3,952 index searches and 11,876 buffers to find user 2's 10 votes, against 47 with the columns the right way round.

```sql
DROP INDEX public.votes_postid_creationdate; /*If you're following along*/

DROP INDEX public.votes_creationdate_postid;
```
