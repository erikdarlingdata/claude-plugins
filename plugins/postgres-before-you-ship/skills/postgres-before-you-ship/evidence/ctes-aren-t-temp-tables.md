# CTEs aren't temp tables: evidence

The card: [CTEs aren't temp tables](../cards/ctes-aren-t-temp-tables.md)

A CTE that picks a random number, referenced twice:

```sql
WITH
    pick AS
(
    SELECT
        RANDOM() AS n
)
SELECT
    p1.n AS first_reference,
    p2.n AS second_reference
FROM pick AS p1
CROSS JOIN pick AS p2;
```

The two columns match every time, on **Postgres 19** and **18**, and they still match with `AS NOT MATERIALIZED`. `RANDOM()` is volatile, so Postgres stores the CTE and reads the stored row twice.

Now the cost of storing it. Build a 100,000-row table:

```sql
CREATE TABLE
    public.cte_demo
(
    id integer NOT NULL
        PRIMARY KEY,
    filler char(200) NOT NULL
        DEFAULT 'x'
);

INSERT INTO
    public.cte_demo
(
    id
)
SELECT
    g
FROM GENERATE_SERIES(1, 100000) AS g;

VACUUM ANALYZE public.cte_demo;
```

Ask a CTE over it for one row, referencing it once:

```sql
EXPLAIN (ANALYZE, BUFFERS)
WITH
    rows_wanted AS
(
    SELECT
        cd.id,
        cd.filler
    FROM public.cte_demo AS cd
)
SELECT
    rw.id
FROM rows_wanted AS rw
WHERE rw.id = 42;
```

The CTE disappears from the plan. Postgres folds it in and finds the row with an index-only scan of the primary key: 3 buffers.

Join it to itself, and it's stored:

```sql
EXPLAIN (ANALYZE, BUFFERS)
WITH
    rows_wanted AS
(
    SELECT
        cd.id,
        cd.filler
    FROM public.cte_demo AS cd
)
SELECT
    rw1.id
FROM rows_wanted AS rw1
JOIN rows_wanted AS rw2
  ON rw2.id = rw1.id
WHERE rw1.id = 42;
```

The plan gets a `CTE rows_wanted` node that reads all 100,000 rows: 2,942 buffers. Both references are CTE Scans that throw away 99,999 rows each. The stored result didn't fit in the default 4 MB of `work_mem`, so it went to disk. On **18** and later the plan says `Storage: Disk  Maximum Storage: 21290kB`, about 21 MB, with 2,661 temp pages written and read back.

Write `AS NOT MATERIALIZED` after the CTE's name and run it again. Each reference becomes its own index-only scan, and the query reads 6 buffers.

That works here because each reference needs one row. It's the wrong call when the CTE is expensive and every reference needs all of it. A `COUNT(*)` over the table, referenced twice, read 276 buffers stored and 552 with `NOT MATERIALIZED`.

A temp table holds the rows like a stored CTE, and it has its own catch. Autovacuum never processes temp tables, so the planner guesses at what's in one until you analyze it:

```sql
CREATE TEMPORARY TABLE
    rows_wanted
AS
SELECT
    cd.id,
    cd.filler
FROM public.cte_demo AS cd
WHERE cd.id <= 50000;

EXPLAIN
SELECT
    rw.id
FROM rows_wanted AS rw
WHERE rw.id = 42;

ANALYZE rows_wanted;
```

Before `ANALYZE`, the estimate for `id = 42` was 66 rows. After, it was 1. Index it too if the next query looks rows up in it.

```sql
DROP TABLE rows_wanted; /*If you're following along*/

DROP TABLE public.cte_demo;
```
