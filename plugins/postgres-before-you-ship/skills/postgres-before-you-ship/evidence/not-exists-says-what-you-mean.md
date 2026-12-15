# NOT EXISTS says what you mean: evidence

The card: [NOT EXISTS says what you mean](../cards/not-exists-says-what-you-mean.md)

On the Stack Overflow 2010 database. Users with no posts, both ways:

```sql
/*Users with no posts, the LEFT JOIN way*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(u.id) AS records
FROM public.users AS u
LEFT JOIN public.posts AS p
  ON p.owneruserid = u.id
WHERE p.id IS NULL;

/*Users with no posts, the NOT EXISTS way*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(u.id) AS records
FROM public.users AS u
WHERE NOT EXISTS
(
    SELECT
        1
    FROM public.posts AS p
    WHERE p.owneruserid = u.id
);
```

Both count 39,174 users. On **Postgres 19**, both got a Nested Loop Anti Join that searches the `owneruserid` index once per user. On **Postgres 18**, the LEFT JOIN got a Parallel Hash Right Join over a Seq Scan of the posts, and only a filter after the join removed the users who had any. Changing its test to `WHERE p.owneruserid IS NULL`, the join column, got 18 to plan an anti join, in 480 ms.

The timings, from the runs behind those plans: on **Postgres 18**, the LEFT JOIN that tested `p.id IS NULL` took 1.8 to 2.1 seconds, and `NOT EXISTS` took 580 to 740 ms. On **Postgres 19**, with the Nested Loop Anti Join for both, each took 200 to 280 ms.

`NOT IN`, against a column that allows NULLs. First, how many NULLs there are:

```sql
SELECT
    COUNT(*) AS posts_without_an_editor
FROM public.posts AS p
WHERE p.lasteditoruserid IS NULL;
```

That's 2.4 million of the 3.7 million posts. Now the question itself:

```sql
/*Users who never last-edited anything, the NOT IN way*/
BEGIN;

SET LOCAL work_mem = '256MB';

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(u.id) AS records
FROM public.users AS u
WHERE u.id NOT IN
(
    SELECT
        p.lasteditoruserid
    FROM public.posts AS p
);

COMMIT;

/*The same question with NOT EXISTS*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(u.id) AS records
FROM public.users AS u
WHERE NOT EXISTS
(
    SELECT
        1
    FROM public.posts AS p
    WHERE p.lasteditoruserid = u.id
);
```

The `SET LOCAL` is there so the first query finishes. With 256 MB, Postgres hashed the 3.7 million editor ids, NULLs included, `Filter: (NOT (ANY (id = (hashed SubPlan any_1).col1)))`, and returned 0 in 2 seconds. At the default 8 MB for hashes, the plan says `SubPlan` without `hashed`, over a Materialize. That walks the list for every user, and it was still running when a 5-minute timeout cancelled it. `NOT EXISTS` got a Parallel Hash Right Anti Join and returned 211,767 in 1.3 to 1.7 seconds.

Adding `WHERE p.lasteditoruserid IS NOT NULL` to the `NOT IN` subquery returns 211,767 too. **Postgres 19** can see that neither side can be NULL now, and plans the same anti join as `NOT EXISTS`. **Postgres 18** still runs it as a SubPlan, so it needs the extra `work_mem` to finish: 1.6 seconds with it, past the timeout without it.

And the opposite question, users with at least one post:

```sql
/*Users with at least one post, the JOIN way, with DISTINCT to undo the duplicates*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT DISTINCT
    u.id,
    u.displayname
FROM public.users AS u
JOIN public.posts AS p
  ON p.owneruserid = u.id
WHERE u.reputation >= 200000;

/*The EXISTS way*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    u.id,
    u.displayname
FROM public.users AS u
WHERE u.reputation >= 200000
AND   EXISTS
(
    SELECT
        1
    FROM public.posts AS p
    WHERE p.owneruserid = u.id
);
```

The 282 users with posts own 324,173 of them. The JOIN produced all 324,173 rows, and a HashAggregate boiled them back down to 282, in 52 to 58 ms. `EXISTS` got a Nested Loop Semi Join that stops at each user's first post: 282 rows in 1.7 to 3 ms.

The backfire's `OR`, and the version that splits it:

```sql
/*One NOT EXISTS with OR: a Nested Loop over every post*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(u.id) AS records
FROM public.users AS u
WHERE u.reputation >= 200000
AND   NOT EXISTS
(
    SELECT
        1
    FROM public.posts AS p
    WHERE p.owneruserid = u.id
    OR    p.lasteditoruserid = u.id
);

/*Two NOT EXISTS: two anti joins*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(u.id) AS records
FROM public.users AS u
WHERE NOT EXISTS
(
    SELECT
        1
    FROM public.posts AS p
    WHERE p.owneruserid = u.id
)
AND   NOT EXISTS
(
    SELECT
        1
    FROM public.posts AS p
    WHERE p.lasteditoruserid = u.id
);
```

The first shows `Join Filter: ((p.owneruserid = u.id) OR (p.lasteditoruserid = u.id))` and millions of rows removed by it, for 291 users, in 3.1 to 3.9 seconds. The same query for every user hit a 2-minute timeout. The second found 37,508 users across the whole table, in 1.6 to 1.9 seconds. There's more on OR in a join in [Index both sides of an OR join, then split it](../cards/index-both-sides-of-an-or-join-then-split-it.md).

And the column you forget to qualify:

```sql
/*The bare id binds to posts, the nearest table that has one*/
SELECT
    COUNT(u.id) AS records
FROM public.users AS u
WHERE NOT EXISTS
(
    SELECT
        1
    FROM public.posts AS p
    WHERE p.owneruserid = id
);

EXPLAIN (ANALYZE)
SELECT
    COUNT(u.id) AS records
FROM public.users AS u
WHERE NOT EXISTS
(
    SELECT
        1
    FROM public.posts AS p
    WHERE p.owneruserid = id
);
```

It returned all 298,611 users. The plan is an InitPlan with one Seq Scan of `posts` that looks for a post whose `owneruserid` equals its own `id`, finds none, and a `One-Time Filter` on the users. It ran in 1.15 to 1.2 seconds. With `u.id` in its place, the same query counts the 39,174 users with no posts.
