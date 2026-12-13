# Variables don't hide their values. Generic plans do.: evidence

The card: [Variables don't hide their values. Generic plans do.](../cards/variables-don-t-hide-their-values.md)

On the Stack Overflow 2010 database, where `posts` has an index on `posttypeid` and a lopsided spread: 2.6 million answers (type 2), 1.1 million questions, and 28 posts of type 3. A function that counts one type through a variable:

```sql
CREATE OR REPLACE FUNCTION
    public.post_type_count
(
    p_posttypeid smallint
)
RETURNS bigint
LANGUAGE plpgsql
AS $f$
DECLARE
    v_posttypeid smallint := p_posttypeid;
    v_posts bigint;
BEGIN
    SELECT
        COUNT(p.score)
    INTO v_posts
    FROM public.posts AS p
    WHERE p.posttypeid = v_posttypeid;

    RETURN v_posts;
END
$f$;
```

Five calls for the common type, then one for the rare type, with `auto_explain` logging the plans inside the function:

```sql
LOAD 'auto_explain';
SET auto_explain.log_min_duration = 0;
SET auto_explain.log_nested_statements = on;

SELECT public.post_type_count(CAST(2 AS smallint));
SELECT public.post_type_count(CAST(2 AS smallint));
SELECT public.post_type_count(CAST(2 AS smallint));
SELECT public.post_type_count(CAST(2 AS smallint));
SELECT public.post_type_count(CAST(2 AS smallint));

EXPLAIN (ANALYZE)
SELECT public.post_type_count(CAST(3 AS smallint));
```

On **Postgres 19**, the five calls logged custom plans, each a parallel seq scan with `Filter: (posttypeid = '2'::smallint)`. The variable's value was right there in the plan. The sixth call went generic, with `Filter: (posttypeid = $3)` and an estimate of 383,738 rows per process, a quarter of the table. It scanned all 3.68 million posts to count 28: 840 to 1,250 ms across runs.

On a fresh connection, the same rare call got `Index Cond: (posttypeid = '3'::smallint)` and took 3.5 ms. So did the rare call after one rare call and five common ones, because the cheap first plan kept the average down. The average keeps moving, though: one rare call and about 200 common ones later, it went generic too.

The fix goes on the function:

```sql
ALTER FUNCTION
    public.post_type_count(smallint)
SET plan_cache_mode = force_custom_plan;
```

After the same five common calls, the rare type took 0.7 ms with an index scan.

The backfire row's case, with the setting inside the body:

```sql
CREATE OR REPLACE FUNCTION
    public.post_type_count_local
(
    p_posttypeid smallint
)
RETURNS bigint
LANGUAGE plpgsql
AS $f$
DECLARE
    v_posts bigint;
BEGIN
    SET LOCAL plan_cache_mode = force_custom_plan;

    SELECT
        COUNT(p.score)
    INTO v_posts
    FROM public.posts AS p
    WHERE p.posttypeid = p_posttypeid;

    RETURN v_posts;
END
$f$;

BEGIN;
SELECT public.post_type_count_local(CAST(3 AS smallint));
SHOW plan_cache_mode;
COMMIT;

BEGIN;
SELECT public.post_type_count(CAST(3 AS smallint));
SHOW plan_cache_mode;
COMMIT;
```

After the first function, the caller's transaction showed `force_custom_plan`. After the second, it showed `auto`. A [SET clause](https://www.postgresql.org/docs/current/sql-createfunction.html) on the function applies when the function is entered and restores the old value when it exits.

```sql
DROP FUNCTION public.post_type_count(smallint); /*If you're following along*/

DROP FUNCTION public.post_type_count_local(smallint);
```
