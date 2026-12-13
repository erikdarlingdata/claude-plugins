# Find the page, then fetch the rows: evidence

The card: [Find the page, then fetch the rows](../cards/find-the-page-then-fetch-the-rows.md)

On the Stack Overflow 2010 database, which has no index on `lastactivitydate`. Make one that ends with `id`, so it holds both the sort order and the key:

```sql
CREATE INDEX
    posts_lastactivitydate_id
ON public.posts
    (lastactivitydate, id);

VACUUM ANALYZE public.posts;
```

At 100 rows a page, page 1 is rows 1 to 100 and page 2 is rows 101 to 200, so page N starts after `OFFSET` (N - 1) \* 100. Page 5,000 starts after 499,900 rows, and ends at row 500,000. Page 5,000, two ways:

```sql
/*Every column, straight from OFFSET*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    p.*
FROM public.posts AS p
ORDER BY
    p.lastactivitydate,
    p.id
OFFSET 499900
LIMIT 100;

/*The keys first, then the columns*/
EXPLAIN (ANALYZE, BUFFERS)
WITH
    paging AS
(
    SELECT
        p.id
    FROM public.posts AS p
    ORDER BY
        p.lastactivitydate,
        p.id
    OFFSET 499900
    LIMIT 100
)
SELECT
    p.*
FROM paging AS pg
JOIN public.posts AS p
  ON p.id = pg.id
ORDER BY
    p.lastactivitydate,
    p.id;
```

On **Postgres 19**:

- Every column straight from `OFFSET`: 279,959 buffers (about 280,000) and 360 to 430 ms. The Index Scan fetched all 500,000 rows from the table up to the end of the page, not just the 100 it returned.
- The keys first, then the columns: 10,245 buffers and 64 to 74 ms. An Index Only Scan counted off 500,000 keys with 0 heap fetches, then 100 lookups by primary key fetched the rows.

The `ROW_NUMBER` version doesn't help here:

```sql
EXPLAIN (ANALYZE, BUFFERS)
WITH
    fetching AS
(
    SELECT
        p.id,
        ROW_NUMBER() OVER
        (
            ORDER BY
                p.lastactivitydate,
                p.id
        ) AS n
    FROM public.posts AS p
)
SELECT
    p.*
FROM fetching AS f
JOIN public.posts AS p
  ON p.id = f.id
WHERE f.n > 499900
AND   f.n <= 500000
ORDER BY
    f.n;
```

Postgres stopped numbering at row 500,000 (the plan shows a `Run Condition` on the WindowAgg), but then merge joined the result against a scan of the primary key: 128,077 buffers and 510 to 560 ms. `OFFSET` on the keys was the faster of the two on **19** and **18**.

Add a total count, and page 1 reads every key in the table:

```sql
EXPLAIN (ANALYZE, BUFFERS)
WITH
    paging AS
(
    SELECT
        p.id,
        COUNT(*) OVER () AS total_rows
    FROM public.posts AS p
    ORDER BY
        p.lastactivitydate,
        p.id
    LIMIT 100
)
SELECT
    p.*,
    pg.total_rows
FROM paging AS pg
JOIN public.posts AS p
  ON p.id = pg.id
ORDER BY
    p.lastactivitydate,
    p.id;
```

738,936 buffers, a spill of about 90 MB to temp files, and 1.1 to 1.2 seconds, against 350 buffers and 0.3 ms without the count. If the screen needs a total, get it once per search, not once per page.

When users only click next and previous, seek from the last row they saw instead of counting to it (keyset paging). Postgres compares rows as a unit, so the condition is one comparison:

```sql
/*The last row the previous page showed, here row 499,900*/
SELECT
    x.lastactivitydate,
    x.id
FROM
(
    SELECT
        p.lastactivitydate,
        p.id
    FROM public.posts AS p
    ORDER BY
        p.lastactivitydate,
        p.id
    OFFSET 499899
    LIMIT 1
) AS x \gset last_

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    p.*
FROM public.posts AS p
WHERE (p.lastactivitydate, p.id) > (CAST(:'last_lastactivitydate' AS timestamp), :last_id)
ORDER BY
    p.lastactivitydate,
    p.id
LIMIT 100;
```

74 buffers and 0.15 ms at row 499,900, the same as page 1, though there's no jumping to page 37. The `\gset` line is psql, standing in for the app remembering the last row.

Write the same condition the long way, and the seek is gone:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    p.*
FROM public.posts AS p
WHERE p.lastactivitydate > CAST(:'last_lastactivitydate' AS timestamp)
OR
(
      p.lastactivitydate = CAST(:'last_lastactivitydate' AS timestamp)
  AND p.id > :last_id
)
ORDER BY
    p.lastactivitydate,
    p.id
LIMIT 100;
```

Postgres can't turn the `OR` into a starting point in the index, so it walked from the beginning and filtered: 279,959 buffers and 350 to 360 ms, as slow as the `OFFSET`.

Sort by a column no index has in order, and every page reads the whole table:

```sql
EXPLAIN (ANALYZE, BUFFERS)
WITH
    paging AS
(
    SELECT
        p.id
    FROM public.posts AS p
    ORDER BY
        p.viewcount DESC,
        p.id
    LIMIT 100
)
SELECT
    p.*
FROM paging AS pg
JOIN public.posts AS p
  ON p.id = pg.id
ORDER BY
    p.viewcount DESC,
    p.id;
```

A parallel scan of all 3.68 million posts, 355,699 buffers and 1.1 seconds, for page 1. The top-N heapsort kept only 100 rows in memory, so the sort was cheap. The scan was the cost.

```sql
DROP INDEX public.posts_lastactivitydate_id; /*If you're following along*/
```
