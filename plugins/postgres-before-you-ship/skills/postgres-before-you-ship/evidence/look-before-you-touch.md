# Look before you touch: evidence

The card: [Look before you touch](../cards/look-before-you-touch.md)

On the Stack Overflow 2010 database. Estimates against actuals:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(u.id) AS users
FROM public.users AS u
WHERE NOT EXISTS
(
    SELECT
        1
    FROM public.posts AS p
    WHERE p.owneruserid = u.id
);
```

On **Postgres 19**, the Nested Loop Anti Join says `rows=111060` in its estimate and `rows=13058.00 loops=3` in its actuals. That's per process. The planner divides its estimate by 2.4 for a leader and two workers, so about 266,500 expected, and the actuals multiply by the three loops, so 39,174 found. The plan was fine anyway, but that's the kind of gap to look for.

Timing every node has a price. To see it, take the parallel workers out of the picture and time the same query three ways, with `\timing` on:

```sql
SET max_parallel_workers_per_gather = 0;

SELECT
    COUNT(u.id) AS users
FROM public.users AS u
WHERE NOT EXISTS
(
    SELECT
        1
    FROM public.posts AS p
    WHERE p.owneruserid = u.id
);

EXPLAIN (ANALYZE)
SELECT
    COUNT(u.id) AS users
FROM public.users AS u
WHERE NOT EXISTS
(
    SELECT
        1
    FROM public.posts AS p
    WHERE p.owneruserid = u.id
);

EXPLAIN (ANALYZE, TIMING OFF)
SELECT
    COUNT(u.id) AS users
FROM public.users AS u
WHERE NOT EXISTS
(
    SELECT
        1
    FROM public.posts AS p
    WHERE p.owneruserid = u.id
);
```

The plan is a serial Merge Anti Join that expects 266,345 rows and finds 39,174. On **Postgres 19** the bare query took 280 to 330 ms. Under `EXPLAIN (ANALYZE)` it took 460 to 470 ms. With `TIMING OFF`, which keeps the row counts and drops the per-node times, it took 320 to 340 ms. On **Postgres 18** the bare query took 280 to 310 ms, `EXPLAIN (ANALYZE)` took 620 to 640 ms, and `TIMING OFF` took 350 to 535 ms. The per-node timing cost more on Postgres 18.

Writes, without keeping them:

```sql
BEGIN;

EXPLAIN (ANALYZE, BUFFERS)
UPDATE
    public.users
SET
    views = views + 1
WHERE id = 22656;

ROLLBACK;
```

The plan for the query the app runs, parameters and all:

```sql
EXPLAIN (GENERIC_PLAN)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.posttypeid = $1;

EXPLAIN
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.posttypeid = 3;
```

The generic plan expects 383,919 rows per process, an average across all the post types, and goes parallel. Typed in with 3, the same query expects 1 row and doesn't. [Variables don't hide their values. Generic plans do.](../cards/variables-don-t-hide-their-values.md) covers when Postgres switches.

`EXPLAIN (ANALYZE)` also throws the result rows away without converting them for the client or reading values stored out of line (TOAST). Add `SERIALIZE` (**Postgres 17** and later) when the query returns big text columns, and the plan gets a Serialization line with that time and the output size.

When a query runs too long to wait for, there's no live plan to peek at in Postgres. From a second session, see what it's doing and what it's waiting on:

```sql
SELECT
    a.pid,
    NOW() - a.query_start AS running_for,
    a.state,
    a.wait_event_type,
    a.wait_event,
    a.query
FROM pg_stat_activity AS a
WHERE a.state = 'active'
AND   a.pid <> PG_BACKEND_PID();
```

A NULL wait event usually means it's on CPU. A `wait_event_type` of `IO`, with an event like `DataFileRead`, means it's reading, and `Lock` means it's blocked. For the plan itself, plain `EXPLAIN` costs nothing, and `auto_explain` in the session that runs the query logs the actual plan when it finishes:

```sql
LOAD 'auto_explain';

SET auto_explain.log_min_duration = '10s';
SET auto_explain.log_analyze = on;
SET auto_explain.log_buffers = on;
SET auto_explain.log_nested_statements = on; /*Plans inside functions too*/
```

It only logs queries that finish. One cancelled by `statement_timeout` left nothing in the log, so give it a timeout long enough to finish, or a smaller slice of the data.

```sql
RESET max_parallel_workers_per_gather; /*If you're following along*/
```
