# Most functions hide their work: evidence

The card: [Most functions hide their work](../cards/most-functions-hide-their-work.md)

On the Stack Overflow 2010 database. First, which labels your functions have:

```sql
SELECT
    p.proname,
    l.lanname,
    p.provolatile, /*i, s, or v*/
    p.proparallel, /*s, r, or u*/
    p.proretset
FROM pg_proc AS p
JOIN pg_language AS l
  ON l.oid = p.prolang
JOIN pg_namespace AS n
  ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
ORDER BY
    p.proname;
```

A date cutoff in PL/pgSQL, with no labels, so `VOLATILE`:

```sql
CREATE OR REPLACE FUNCTION
    public.cutoff(days integer)
RETURNS timestamp
LANGUAGE plpgsql
AS
$$
BEGIN
    RETURN CAST('2010-12-31' AS timestamp) - MAKE_INTERVAL(days => days);
END;
$$;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS users
FROM public.users AS u
WHERE u.creationdate >= public.cutoff(7);

ALTER FUNCTION public.cutoff(integer) STABLE;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS users
FROM public.users AS u
WHERE u.creationdate >= public.cutoff(7);
```

The first plan is a Seq Scan with `Filter: (creationdate >= cutoff(7))`, calling the function for all 298,611 users to find 4,178, in 128 to 136 ms. The second is an Index Only Scan on `users_creationdate` with the same expression as its Index Cond, called once, in 0.5 ms.

A popularity test, in PL/pgSQL and then in SQL:

```sql
CREATE OR REPLACE FUNCTION
    public.is_popular(score integer, viewcount integer)
RETURNS boolean
LANGUAGE plpgsql
IMMUTABLE
AS
$$
BEGIN
    RETURN score >= 10 OR viewcount >= 10000;
END;
$$;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE public.is_popular(p.score, p.viewcount);

ALTER FUNCTION public.is_popular(integer, integer) PARALLEL SAFE;

/*Run the EXPLAIN again here*/

CREATE OR REPLACE FUNCTION
    public.is_popular_sql(score integer, viewcount integer)
RETURNS boolean
LANGUAGE sql
IMMUTABLE
AS
$$
    SELECT score >= 10 OR viewcount >= 10000;
$$;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE public.is_popular_sql(p.score, p.viewcount);

ALTER FUNCTION public.is_popular_sql(integer, integer) PARALLEL SAFE;

/*And again here*/
```

All four count 500,398 posts. The PL/pgSQL version ran a serial Seq Scan with `Filter: is_popular(score, viewcount)`, 2.1 to 2.5 seconds, and a Parallel Seq Scan once it was labeled, 1.4 to 1.5 seconds. The SQL version was inlined: its Filter line shows `((score >= 10) OR (viewcount >= 10000))`, with no function in sight. It still ran serially, 1.1 seconds, because Postgres checks parallel safety before it inlines anything. Labeled `PARALLEL SAFE`, it ran in parallel in 0.9 to 1.1 seconds, about what the bare expression takes.

A function that returns a table of questions, both ways:

```sql
CREATE OR REPLACE FUNCTION
    public.questions_plpgsql()
RETURNS SETOF public.posts
LANGUAGE plpgsql
STABLE
AS
$$
BEGIN
    RETURN QUERY
    SELECT
        p.*
    FROM public.posts AS p
    WHERE p.posttypeid = 1;
END;
$$;

CREATE OR REPLACE FUNCTION
    public.questions_sql()
RETURNS SETOF public.posts
LANGUAGE sql
STABLE
AS
$$
    SELECT
        p.*
    FROM public.posts AS p
    WHERE p.posttypeid = 1;
$$;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    q.id,
    q.title
FROM public.questions_plpgsql() AS q
WHERE q.id = 4;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    q.id,
    q.title
FROM public.questions_sql() AS q
WHERE q.id = 4;
```

The PL/pgSQL version is a Function Scan: it stored all 1,088,535 questions, 920 MB of them written to temporary files, then filtered out all but one, in 2 to 3.7 seconds. The planner guessed 1,000 rows coming out of the function, its default for a set-returning function whatever it returns, and the filter on `id` cut that to an estimate of 5. The SQL version became an Index Scan on the posts primary key with `Filter: (posttypeid = 1)`, in 0.03 ms. Leave the `STABLE` off the SQL version, and it's a Function Scan too.

The risk, with a function for each user's latest badge, and the join that keeps users with no badges. The outer filter is users with a reputation of 1,000 or more:

```sql
CREATE OR REPLACE FUNCTION
    public.latest_badge(user_id integer)
RETURNS TABLE
(
    badge_name varchar(50),
    badge_date timestamp
)
LANGUAGE sql
STABLE
PARALLEL SAFE
AS
$$
    SELECT
        b.name,
        b.date
    FROM public.badges AS b
    WHERE b.userid = user_id
    ORDER BY
        b.date DESC
    LIMIT 1;
$$;

SELECT
    COUNT(*) AS users
FROM public.users AS u
CROSS JOIN LATERAL public.latest_badge(u.id) AS lb
WHERE u.reputation >= 1000;

SELECT
    COUNT(*) AS users
FROM public.users AS u
LEFT JOIN LATERAL public.latest_badge(u.id) AS lb
  ON true
WHERE u.reputation >= 1000;
```

Of the 72,308 users with a reputation of 1,000 or more, `CROSS JOIN LATERAL` returned 63,039, and `LEFT JOIN LATERAL ... ON true` returned all 72,308, because it keeps the users the function returns nothing for. Without the reputation filter, the `LEFT JOIN LATERAL` returned all 298,611 users. The counts were the same on **Postgres 19** and **18**.

The backfire, with a settings table and a function that lies about it:

```sql
CREATE TABLE
    public.app_settings
(
    min_reputation integer NOT NULL
);

INSERT INTO
    public.app_settings
(
    min_reputation
)
VALUES
    (100000);

CREATE OR REPLACE FUNCTION
    public.min_reputation()
RETURNS integer
LANGUAGE sql
IMMUTABLE
AS
$$
    SELECT
        s.min_reputation
    FROM public.app_settings AS s;
$$;

PREPARE
    top_users
AS
SELECT
    COUNT(*) AS users
FROM public.users AS u
WHERE u.reputation >= public.min_reputation();

EXECUTE top_users;

UPDATE
    public.app_settings
SET
    min_reputation = 200000;

EXECUTE top_users;

EXPLAIN
EXECUTE top_users;
```

Both executions return 803, and the plan says why: `Index Cond: (reputation >= 100000)`. The same query run fresh returns 291. Relabel the function `STABLE` and the plan keeps the function call, which runs each time the query does.

```sql
DEALLOCATE top_users; /*If you're following along*/

DROP FUNCTION public.cutoff(integer);

DROP FUNCTION public.is_popular(integer, integer);

DROP FUNCTION public.is_popular_sql(integer, integer);

DROP FUNCTION public.questions_plpgsql();

DROP FUNCTION public.questions_sql();

DROP FUNCTION public.min_reputation();

DROP FUNCTION public.latest_badge(integer);

DROP TABLE public.app_settings;
```
