# Dev lied to you: evidence

The card: [Dev lied to you](../cards/dev-lied-to-you.md)

On the Stack Overflow 2010 database. Vote type 2 is 7.86 million upvotes, and type 8 is 12,899 bounty starts. With an index on the vote type:

```sql
CREATE INDEX
    votes_votetypeid
ON public.votes
    (votetypeid);

ANALYZE public.votes;

PREPARE
    vote_owners(smallint)
AS
SELECT
    p.owneruserid,
    COUNT(*) AS votes
FROM public.votes AS v
JOIN public.posts AS p
  ON p.id = v.postid
WHERE v.votetypeid = $1
GROUP BY
    p.owneruserid
ORDER BY
    votes DESC
LIMIT 10;
```

Expensive values first, in a fresh session:

```sql
EXPLAIN (ANALYZE) EXECUTE vote_owners(2); /*Custom plans, 1 through 5*/
EXPLAIN (ANALYZE) EXECUTE vote_owners(2);
EXPLAIN (ANALYZE) EXECUTE vote_owners(2);
EXPLAIN (ANALYZE) EXECUTE vote_owners(2);
EXPLAIN (ANALYZE) EXECUTE vote_owners(2);
EXPLAIN (ANALYZE) EXECUTE vote_owners(2); /*Generic from here*/

EXPLAIN (ANALYZE) EXECUTE vote_owners(8); /*Gets the generic plan*/

SET plan_cache_mode = force_custom_plan;

EXPLAIN (ANALYZE) EXECUTE vote_owners(8);
```

The sixth plan for type 2 says `Recheck Cond: (votetypeid = $1)`: a generic plan, a Parallel Hash Join between a bitmap scan of the votes and a Parallel Seq Scan of all 3.7 million posts. Type 8 ran on it, reading every post to join 12,376 votes, in 1.6 seconds on **Postgres 19** and 1.9 to 2.1 on **Postgres 18**. With `force_custom_plan`, type 8 got a Nested Loop into the posts primary key: 160 to 180 ms on 19 and 440 to 530 ms on 18.

Cheap values first, in another fresh session, went differently. Six runs of type 8 all got custom Nested Loop plans, 220 to 230 ms on 19, because the generic plan's cost never looked competitive with them. Type 2 then got its own custom hash join. So in Postgres the risky order is expensive first, which is the opposite of what you'd guess from SQL Server.

The statistics part, if you want to see it: dump the statistics on their own with `pg_dump --statistics-only --table=public.votes`, load the output into a database where `public.votes` has 1,000 rows, and look at the estimates in `EXPLAIN`. `pg_class` said 9,488,307 rows, and the plan still estimated 850 for type 2.

The price of forcing custom plans, with `\timing` on. A PL/pgSQL loop of 100,000 primary key lookups, first with the default plan cache mode and then with `force_custom_plan`:

```sql
RESET plan_cache_mode;

DO
$$
DECLARE
    i integer;
BEGIN
    FOR i IN 1..100000
    LOOP
        PERFORM
            1
        FROM public.users AS u
        WHERE u.id = i;
    END LOOP;
END;
$$;

SET plan_cache_mode = force_custom_plan;

DO
$$
DECLARE
    i integer;
BEGIN
    FOR i IN 1..100000
    LOOP
        PERFORM
            1
        FROM public.users AS u
        WHERE u.id = i;
    END LOOP;
END;
$$;

RESET plan_cache_mode;
```

With the cached generic plan the loop took 0.3 seconds. With `force_custom_plan` it took 1.4 to 1.5 seconds, because every lookup was planned again.

```sql
DROP INDEX public.votes_votetypeid; /*If you're following along*/
```
