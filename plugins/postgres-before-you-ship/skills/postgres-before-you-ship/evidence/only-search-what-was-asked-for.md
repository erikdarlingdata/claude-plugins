# Only search what was asked for: evidence

The card: [Only search what was asked for](../cards/only-search-what-was-asked-for.md)

On the Stack Overflow 2010 database. Add the index a search by date wants:

```sql
CREATE INDEX
    posts_creationdate
ON public.posts
    (creationdate);

ANALYZE public.posts;
```

The catch-all version:

```sql
CREATE OR REPLACE FUNCTION
    public.search_posts
(
    p_owneruserid integer DEFAULT NULL,
    p_creationdate timestamp DEFAULT NULL,
    p_posttypeid smallint DEFAULT NULL
)
RETURNS TABLE
(
    id integer,
    score integer,
    title varchar
)
LANGUAGE plpgsql
AS $f$
BEGIN
    RETURN QUERY
    SELECT
        p.id,
        p.score,
        p.title
    FROM public.posts AS p
    WHERE (p.owneruserid = p_owneruserid OR p_owneruserid IS NULL)
    AND   (p.creationdate >= p_creationdate OR p_creationdate IS NULL)
    AND   (p.posttypeid = p_posttypeid OR p_posttypeid IS NULL);
END
$f$;
```

Run it in an unlucky order, with `auto_explain` logging the plans inside the function:

```sql
LOAD 'auto_explain';
SET auto_explain.log_min_duration = 0;
SET auto_explain.log_nested_statements = on;

/*Five searches for every question, all of history*/
SELECT COUNT(*) FROM public.search_posts(p_posttypeid => CAST(1 AS smallint));
SELECT COUNT(*) FROM public.search_posts(p_posttypeid => CAST(1 AS smallint));
SELECT COUNT(*) FROM public.search_posts(p_posttypeid => CAST(1 AS smallint));
SELECT COUNT(*) FROM public.search_posts(p_posttypeid => CAST(1 AS smallint));
SELECT COUNT(*) FROM public.search_posts(p_posttypeid => CAST(1 AS smallint));

/*Then one user, who has 10 posts*/
EXPLAIN (ANALYZE)
SELECT COUNT(*) FROM public.search_posts(p_owneruserid => 2);
```

On **Postgres 19**, the first five calls logged custom plans with the value filled in: `Filter: (posttypeid = '1'::smallint)`, the only filter left. The sixth switched to the generic plan, a parallel seq scan with every predicate still in it:

```text
Filter: (((owneruserid = $1) OR ($1 IS NULL)) AND ((creationdate >= $2) OR ($2 IS NULL)) AND ((posttypeid = $3) OR ($3 IS NULL)))
```

The user's 10 posts took 1,010 to 1,080 ms. In a session where the user searched first, the same call took 0.6 ms with `Index Cond: (owneruserid = 2)`, so the order is what decides it.

The first fix is one line, and the same order afterward kept seeking:

```sql
ALTER FUNCTION
    public.search_posts(integer, timestamp, smallint)
SET plan_cache_mode = force_custom_plan;
```

The user search took 0.5 ms and a date search for the last week 18 ms, after the same five broad calls.

That 0.5 ms is the whole call. The planning is a part of it, and you can see it by asking for the planning time of the function's query as a prepared statement, with the values it was called with:

```sql
SET plan_cache_mode = force_custom_plan;

PREPARE search_body(integer, timestamp, smallint) AS
SELECT
    p.id,
    p.score,
    p.title
FROM public.posts AS p
WHERE (p.owneruserid = $1 OR $1 IS NULL)
AND   (p.creationdate >= $2 OR $2 IS NULL)
AND   (p.posttypeid = $3 OR $3 IS NULL);

/*Run this ten times in the same session*/
EXPLAIN (ANALYZE)
EXECUTE search_body(2, NULL, NULL);

DEALLOCATE search_body;

RESET plan_cache_mode;
```

The first call in a session reported `Planning Time: 0.631 ms`. The calls after it planned in 0.1 to 0.3 ms, and each one planned again, because `force_custom_plan` never reuses a plan. The execution time of the seek was a few hundredths of a millisecond. The 0.5 ms and 0.6 ms in this section are whole-call times, planning included.

The dynamic SQL version, which only adds the filters that were passed:

```sql
CREATE OR REPLACE FUNCTION
    public.search_posts_dynamic
(
    p_owneruserid integer DEFAULT NULL,
    p_creationdate timestamp DEFAULT NULL,
    p_posttypeid smallint DEFAULT NULL
)
RETURNS TABLE
(
    id integer,
    score integer,
    title varchar
)
LANGUAGE plpgsql
AS $f$
DECLARE
    v_sql text := 'SELECT p.id, p.score, p.title FROM public.posts AS p WHERE true';
BEGIN
    IF p_owneruserid IS NOT NULL THEN
        v_sql := v_sql || ' AND p.owneruserid = $1';
    END IF;

    IF p_creationdate IS NOT NULL THEN
        v_sql := v_sql || ' AND p.creationdate >= $2';
    END IF;

    IF p_posttypeid IS NOT NULL THEN
        v_sql := v_sql || ' AND p.posttypeid = $3';
    END IF;

    RAISE DEBUG '%', v_sql;

    RETURN QUERY EXECUTE v_sql
    USING p_owneruserid, p_creationdate, p_posttypeid;
END
$f$;
```

After the same five broad calls, the user search took 0.6 ms and the date search 20 ms. `EXECUTE` plans its string on every call and never caches it, so there's no generic plan to fall into. Run `SET client_min_messages = debug;` first to see the query it built. Unused parameters in `USING` are fine: the string only refers to the ones it needs.

The backfire row's test, a date-only query the way a driver would prepare it:

```sql
PREPARE by_date(timestamp) AS
SELECT
    p.id,
    p.score,
    p.title
FROM public.posts AS p
WHERE p.creationdate >= $1;

/*Five runs across all of history. EXPLAIN (ANALYZE) runs them without printing 3.68 million rows*/
EXPLAIN (ANALYZE) EXECUTE by_date(CAST('2008-01-01' AS timestamp));
EXPLAIN (ANALYZE) EXECUTE by_date(CAST('2008-01-01' AS timestamp));
EXPLAIN (ANALYZE) EXECUTE by_date(CAST('2008-01-01' AS timestamp));
EXPLAIN (ANALYZE) EXECUTE by_date(CAST('2008-01-01' AS timestamp));
EXPLAIN (ANALYZE) EXECUTE by_date(CAST('2008-01-01' AS timestamp));

EXPLAIN (ANALYZE, BUFFERS)
EXECUTE by_date(CAST('2010-12-25' AS timestamp));

EXPLAIN (ANALYZE, BUFFERS)
EXECUTE by_date(CAST('2008-01-01' AS timestamp));

DEALLOCATE by_date;
```

The five broad runs got custom seq scans, 1.3 to 1.4 seconds each. The sixth went generic, an index scan on `creationdate >= $1`: 18 to 23 ms for the last week. Reused for all of history, it read 512,612 buffers in 2.1 to 2.3 seconds, where a fresh plan scanned the table in 1.35.

```sql
DROP FUNCTION public.search_posts(integer, timestamp, smallint); /*If you're following along*/

DROP FUNCTION public.search_posts_dynamic(integer, timestamp, smallint);

DROP INDEX public.posts_creationdate;
```
