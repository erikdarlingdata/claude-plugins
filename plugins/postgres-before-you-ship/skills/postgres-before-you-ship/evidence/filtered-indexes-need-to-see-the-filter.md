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

Person 7 has 1,429 open tasks, and the index holding every person's open tasks is 88 kB:

```sql
SELECT
    COUNT(*) AS open_tasks
FROM public.tasks AS t
WHERE t.assigned_to = 7
AND   NOT t.is_done;

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.tasks_open')) AS index_size;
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

The first two are Index Only Scans on `tasks_open`, and each took 4 buffers and about 0.2 ms. The forced generic plan is a Parallel Seq Scan that read the whole table, 7,353 buffers, in 30 to 41 ms. Results were the same on **Postgres 19** and **18**.

When the query needs a column the index doesn't carry, the index is still used, but the table has to be visited for each task:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS open_tasks
FROM public.tasks AS t
WHERE t.assigned_to = 7
AND   NOT t.is_done
AND   t.id > 0;
```

That was a Bitmap Heap Scan on `tasks_open` with 1,432 buffers instead of 4.

The planner can also work out simple implications. An index on the high-priority rows:

```sql
CREATE INDEX
    tasks_high
ON public.tasks
    (assigned_to)
WHERE priority > 7;

EXPLAIN
SELECT
    COUNT(*) AS high_tasks
FROM public.tasks AS t
WHERE t.assigned_to = 7
AND   t.priority > 8;

EXPLAIN
SELECT
    COUNT(*) AS high_tasks
FROM public.tasks AS t
WHERE t.assigned_to = 7
AND   t.priority > 6;
```

The `priority > 8` query used `tasks_high` in a Bitmap Index Scan, because anything over 8 is also over 7. The `priority > 6` query didn't, because it wants rows the index doesn't hold, and it was a Parallel Seq Scan. That was the same on both versions.

```sql
DROP TABLE public.tasks; /*If you're following along*/
```
