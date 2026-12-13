# UNION ALL isn't always faster: evidence

The card: [UNION ALL isn't always faster](../cards/union-all-isn-t-always-faster.md)

On the Stack Overflow 2010 database. First, two halves that can't share a row:

```sql
/*Two sets that can't overlap: a post has one type*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM
(
    SELECT
        p.id
    FROM public.posts AS p
    WHERE p.posttypeid = 1

    UNION /*Swap in UNION ALL*/

    SELECT
        p.id
    FROM public.posts AS p
    WHERE p.posttypeid = 2
) AS x;
```

On **Postgres 19**, `UNION` read both halves in id order from the primary key, merged them with a Merge Append, and ran a Unique over 3.7 million rows to remove duplicates that couldn't exist. It ran serially, in 3.1 to 3.4 seconds. `UNION ALL` got a Parallel Append of two index-only scans on `posttypeid`, in 390 to 420 ms, and counted the same 3,679,646. **Postgres 18** made the same choices: 3.9 to 4.3 seconds against 0.6 to 1.0.

Then two halves that overlap: post owners and last editors, 4.9 million ids for about 293,000 distinct users:

```sql
/*Two sets that overlap a lot, feeding a join: everyone who owns or last edited a post, and their latest badge*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS users,
    MAX(lb.last_badge) AS latest_badge
FROM
(
    SELECT
        x.userid,
        MAX(b.date) AS last_badge
    FROM
    (
        SELECT
            p.owneruserid AS userid
        FROM public.posts AS p

        UNION /*Swap in UNION ALL*/

        SELECT
            p.lasteditoruserid AS userid
        FROM public.posts AS p
        WHERE p.lasteditoruserid IS NOT NULL
    ) AS x
    JOIN public.badges AS b
      ON b.userid = x.userid
    GROUP BY
        x.userid
) AS lb;
```

Both versions find the same 202,131 users with badges, and the same latest badge. On **Postgres 18**, `UNION` removed the duplicates before a hash join in 5.6 to 6.2 seconds. `UNION ALL` sent every copy of every id into a Merge Join with 1.1 million badges, which produced 258 million rows on the way to the same answer, in 35 seconds.

**Postgres 19** added eager aggregation: it can group the badges by user before the join, so each user id meets one row instead of all of that user's badges. The plan shows a Partial HashAggregate under the join, and the `UNION ALL` version's join produced 4.5 million rows instead of 258 million. It took 3.6 seconds, against 2.6 to 2.8 for `UNION`. With `SET enable_eager_aggregate = off`, 19 went back to the old plan, in 30 seconds.
