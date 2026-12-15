# Plan advice, not hints: evidence

The card: [Plan advice, not hints](../cards/plan-advice-instead-of-hints.md)

On **Postgres 19**, with the Stack Overflow 2010 database. The `votes` table has 9.46 million rows:

```sql
SELECT
    COUNT(*) AS votes
FROM public.votes AS v;
```

What the planner chose, as advice:

```sql
LOAD 'pg_plan_advice';

EXPLAIN (COSTS OFF, PLAN_ADVICE)
SELECT
    v.id,
    v.votetypeid
FROM public.votes AS v
WHERE v.postid = 4000000
ORDER BY
    v.id
LIMIT 5;
```

The output ends with `Generated Plan Advice:`, here `INDEX_SCAN(v public.pk_votes__id)` and `GATHER_MERGE(v)`. There's no index on `postid`, so the default plan walks the primary key and filters every row it passes. Run it with `\timing` on, and with buffers:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    v.id,
    v.votetypeid
FROM public.votes AS v
WHERE v.postid = 4000000
ORDER BY
    v.id
LIMIT 5;
```

It walked the primary key through all 9.46 million votes and read about 112,000 buffers. Now steer it:

```sql
SET pg_plan_advice.advice = 'SEQ_SCAN(v)';

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    v.id,
    v.votetypeid
FROM public.votes AS v
WHERE v.postid = 4000000
ORDER BY
    v.id
LIMIT 5;

RESET pg_plan_advice.advice;
```

The plan switched to a Parallel Seq Scan under a Sort, about 60,000 buffers, which is every page of the table, and ended with `Supplied Plan Advice: SEQ_SCAN(v) /* matched */`.

Each plan ran several times. The first run of each read from disk, so it was the cold one: 1,154 ms for the default plan and 1,561 ms with `SEQ_SCAN(v)`. Every run after that was warm. The default plan took 765 to 767 ms warm, and `SEQ_SCAN(v)` took 270 to 290 ms warm (271 to 289 in the test). The cold run was slower than the warm one for both, and the warm default plan was about 2.7 times slower than the advised one.

On **Postgres 18**, the module doesn't exist:

```sql
LOAD 'pg_plan_advice';
```

It fails with `ERROR: could not access file "pg_plan_advice": No such file or directory`.

`pg_stash_advice` stores advice by query ID, and it has to be in `shared_preload_libraries` too. Create the extension, make a stash, and put the same advice in it. The query ID comes from `EXPLAIN (VERBOSE)`, which prints it on a `Query Identifier:` line. Yours will differ from the one here:

```sql
CREATE EXTENSION pg_stash_advice;

SELECT pg_create_advice_stash('votes_stash');

SELECT pg_set_stashed_advice('votes_stash', 9117401073064138851, 'SEQ_SCAN(v)');
```

With `pg_stash_advice.stash_name` empty, which is its default, the stash did nothing. The same query still got the Parallel Index Scan and no `Supplied Plan Advice` line:

```sql
SHOW pg_stash_advice.stash_name;

EXPLAIN (COSTS OFF)
SELECT
    v.id,
    v.votetypeid
FROM public.votes AS v
WHERE v.postid = 4000000
ORDER BY
    v.id
LIMIT 5;
```

Once the session named the stash, the plan switched to the Parallel Seq Scan under a Sort, with `SEQ_SCAN(v) /* matched */` at the end:

```sql
SET pg_stash_advice.stash_name = 'votes_stash';

EXPLAIN (COSTS OFF)
SELECT
    v.id,
    v.votetypeid
FROM public.votes AS v
WHERE v.postid = 4000000
ORDER BY
    v.id
LIMIT 5;

RESET pg_stash_advice.stash_name;
```

To name it for every new session, set it on the role. After a reconnect, the setting was `votes_stash` and the plan had the advice again, with no `SET` in the session:

```sql
ALTER ROLE postgres IN DATABASE stackoverflow2010 SET pg_stash_advice.stash_name = 'votes_stash';

\connect stackoverflow2010

SHOW pg_stash_advice.stash_name;

EXPLAIN (COSTS OFF)
SELECT
    v.id,
    v.votetypeid
FROM public.votes AS v
WHERE v.postid = 4000000
ORDER BY
    v.id
LIMIT 5;
```

```sql
ALTER ROLE postgres IN DATABASE stackoverflow2010 RESET pg_stash_advice.stash_name;

\connect stackoverflow2010

SELECT pg_drop_advice_stash('votes_stash'); /*If you're following along*/

DROP EXTENSION pg_stash_advice;
```

The planner's `enable_` settings, on two new tables of 100,000 rows each and not the Stack Overflow database:

```sql
CREATE TABLE
    public.small_a
(
    id integer PRIMARY KEY,
    v integer NOT NULL
);

CREATE TABLE
    public.small_b
(
    id integer PRIMARY KEY,
    a_id integer NOT NULL,
    v integer NOT NULL
);

INSERT INTO
    public.small_a
SELECT
    g.i,
    g.i
FROM GENERATE_SERIES(1, 100000) AS g(i);

INSERT INTO
    public.small_b
SELECT
    g.i,
    g.i,
    g.i
FROM GENERATE_SERIES(1, 100000) AS g(i);

VACUUM ANALYZE public.small_a;

VACUUM ANALYZE public.small_b;

EXPLAIN (COSTS OFF)
SELECT
    a.v,
    b.v
FROM public.small_b AS b
JOIN public.small_a AS a
  ON a.id = b.a_id
WHERE b.id BETWEEN 1 AND 10;

SET enable_nestloop = off;

EXPLAIN (COSTS OFF)
SELECT
    a.v,
    b.v
FROM public.small_b AS b
JOIN public.small_a AS a
  ON a.id = b.a_id
WHERE b.id BETWEEN 1 AND 10;

EXPLAIN (COSTS OFF)
SELECT
    COUNT(*) AS pairs
FROM public.small_b AS b
JOIN public.small_a AS a
  ON a.v < b.v
WHERE b.id BETWEEN 1 AND 10;

BEGIN;

SELECT
    COUNT(*) AS other_work
FROM public.small_a AS a;

COMMIT;

SHOW enable_nestloop;

RESET enable_nestloop;
```

The first plan was a Nested Loop with an Index Scan on each primary key. After the `SET`, the same query got a Hash Join over a Seq Scan of all of `small_a`. The third query joins on `<`, which only a nested loop can do, so its plan was still a Nested Loop, marked `Disabled: true`. After another transaction in the session had committed, `SHOW` still said `off`. Results were the same on **Postgres 19** and **18**.

```sql
DROP TABLE public.small_a, public.small_b; /*If you're following along*/
```
