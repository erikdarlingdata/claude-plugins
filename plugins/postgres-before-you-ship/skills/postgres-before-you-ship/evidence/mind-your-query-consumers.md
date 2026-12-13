# Mind your query consumers: evidence

The card: [Mind your query consumers](../cards/mind-your-query-consumers.md)

What Postgres tracks, on a scratch table with a view and three functions that read the same column:

```sql
CREATE TABLE
    public.consumer_demo
(
    id integer PRIMARY KEY,
    display_name text,
    reputation integer
);

CREATE VIEW
    public.consumer_view
AS
SELECT
    d.id,
    d.display_name,
    d.reputation
FROM public.consumer_demo AS d;

CREATE FUNCTION
    public.consumer_plpgsql()
RETURNS bigint
LANGUAGE plpgsql
AS
$$
BEGIN
    RETURN
    (
        SELECT
            SUM(d.reputation)
        FROM public.consumer_demo AS d
    );
END;
$$;

CREATE FUNCTION
    public.consumer_quoted()
RETURNS bigint
LANGUAGE sql
AS
$$
    SELECT
        SUM(d.reputation)
    FROM public.consumer_demo AS d;
$$;

CREATE FUNCTION
    public.consumer_atomic()
RETURNS bigint
LANGUAGE sql
BEGIN ATOMIC
    SELECT
        SUM(d.reputation)
    FROM public.consumer_demo AS d;
END;
```

```sql
ALTER TABLE
    public.consumer_demo
RENAME COLUMN
    display_name TO displayname;

SELECT
    PG_GET_VIEWDEF('public.consumer_view');
```

The view follows the rename, and keeps its own output name: `displayname AS display_name`. Its readers see no change.

```sql
/*Fails: rule _RETURN on view consumer_view depends on column "reputation"*/
ALTER TABLE
    public.consumer_demo
ALTER COLUMN
    reputation TYPE bigint;

DROP VIEW public.consumer_view;

/*Fails: function consumer_atomic() depends on column reputation of table consumer_demo*/
ALTER TABLE
    public.consumer_demo
DROP COLUMN
    reputation;

DROP FUNCTION public.consumer_atomic();

/*Succeeds*/
ALTER TABLE
    public.consumer_demo
DROP COLUMN
    reputation;

/*Both fail: column d.reputation does not exist*/
SELECT
    public.consumer_plpgsql();

SELECT
    public.consumer_quoted();
```

Nothing warned about the last two until they ran. If you're following along, clean up with `DROP TABLE public.consumer_demo` and a `DROP FUNCTION` for each of them.

To find callers Postgres doesn't track, search function bodies for the name, then do the same in the application's code:

```sql
SELECT
    CAST(p.oid AS regprocedure) AS function_name
FROM pg_proc AS p
WHERE p.prosrc ILIKE '%consumer_demo%';
```

It's a text search, so it finds comments and misses names built in dynamic SQL.
