# Partial indexes need to see the filter: evidence

The card: [Partial indexes need to see the filter](../cards/filtered-indexes-need-to-see-the-filter.md)

A million tasks, and a partial index on the open ones:

```sql
CREATE TABLE
    public.tasks
(
    id integer PRIMARY KEY,
    assigned_to integer NOT NULL,
    is_done boolean NOT NULL,
    priority integer NOT NULL,
    title text NOT NULL
);

INSERT INTO
    public.tasks
SELECT
    g.i,
    (g.i / 7) % 50,
    g.i % 100 <> 0,
    g.i % 10,
    'task ' || g.i
FROM GENERATE_SERIES(1, 1000000) AS g(i);

CREATE INDEX
    tasks_open
ON public.tasks
    (assigned_to)
WHERE NOT is_done;

VACUUM ANALYZE public.tasks;
```

The filter written in, and the filter as a parameter:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS open_tasks
FROM public.tasks AS t
WHERE t.assigned_to = 7
AND   NOT t.is_done;

PREPARE
    open_tasks(integer, boolean)
AS
SELECT
    COUNT(*) AS open_tasks
FROM public.tasks AS t
WHERE t.assigned_to = $1
AND   t.is_done = $2;

EXPLAIN (ANALYZE, BUFFERS)
EXECUTE open_tasks(7, false);

SET plan_cache_mode = force_generic_plan;

EXPLAIN (ANALYZE, BUFFERS)
EXECUTE open_tasks(7, false);

RESET plan_cache_mode;
```

The first two are Index Only Scans on `tasks_open`. The forced generic plan is a Parallel Seq Scan. Results were the same on **Postgres 19** and **18**.

```sql
DROP TABLE public.tasks; /*If you're following along*/
```
