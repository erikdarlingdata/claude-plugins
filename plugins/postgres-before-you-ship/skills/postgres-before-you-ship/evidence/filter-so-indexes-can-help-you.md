# Filter so indexes can help you: evidence

The card: [Filter so indexes can help you](../cards/filter-so-indexes-can-help-you.md)

On the Stack Overflow 2010 database, where `users` has indexes on `creationdate` and `displayname`. Three pairs. In each, the first query wraps the column and the second leaves it bare. The first and third pairs return the same rows. The cast in the middle pair also throws away the time, so its ten are any ten from the last day:

```sql
/*Users who joined in 2009*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS users_2009
FROM public.users AS u
WHERE EXTRACT(YEAR FROM u.creationdate) = 2009;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS users_2009
FROM public.users AS u
WHERE u.creationdate >= CAST('2009-01-01' AS timestamp)
AND   u.creationdate < CAST('2010-01-01' AS timestamp);

/*The ten newest users*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    u.id,
    u.displayname
FROM public.users AS u
ORDER BY
    CAST(u.creationdate AS date) DESC
LIMIT 10;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    u.id,
    u.displayname
FROM public.users AS u
ORDER BY
    u.creationdate DESC
LIMIT 10;

/*Users who joined on one day*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS one_day
FROM public.users AS u
WHERE CAST(u.creationdate AS date) = CAST('2009-03-15' AS date);

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS one_day
FROM public.users AS u
WHERE u.creationdate >= CAST('2009-03-15' AS timestamp)
AND   u.creationdate < CAST('2009-03-16' AS timestamp);
```

On **Postgres 19**:

- Users from 2009: `EXTRACT` read the whole `creationdate` index and filtered it, 821 buffers. The date range sought it, 217 buffers.
- The ten newest: sorting by the cast scanned the table in parallel and kept the top ten of 298,611 rows, 5,513 buffers. Sorting by the bare column read the index backward, 4 buffers.
- One day: the cast to `date` read the whole index again, 821 buffers for 80 users, where the range read 4.

A CTE doesn't hide the expression from anything:

```sql
EXPLAIN
WITH
    by_year AS
(
    SELECT
        u.id,
        EXTRACT(YEAR FROM u.creationdate) AS created_year
    FROM public.users AS u
)
SELECT
    COUNT(*) AS users_2009
FROM by_year AS b
WHERE b.created_year = 2009;
```

Same plan, same `Filter: (EXTRACT(year FROM creationdate) = '2009'::numeric)`. Postgres folds a CTE that's used once into the query before planning it.

Then the wildcards:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS jons
FROM public.users AS u
WHERE u.displayname LIKE 'Jon%';
```

No leading wildcard, and it still read the whole `displayname` index: 856 buffers for 1,366 users. This database uses the `en_US.utf8` collation, and a B-tree index built under it sorts text by language rules that `LIKE` can't use to find a starting point. An index with the pattern operator class can:

```sql
CREATE INDEX
    users_displayname_pattern
ON public.users
    (displayname varchar_pattern_ops);

ANALYZE public.users;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS jons
FROM public.users AS u
WHERE u.displayname LIKE 'Jon%';

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS sons
FROM public.users AS u
WHERE u.displayname LIKE '%son';
```

- `LIKE 'Jon%'` sought the new index, 8 buffers.
- `LIKE '%son'` still read all of it, 856 buffers. A leading wildcard needs a trigram index from `pg_trgm`.

Use `text_pattern_ops` for `text` columns. A database created with the `C` collation gets prefix seeks from ordinary indexes, at the cost of sorting text by byte value.

And the risk row's case, where a careless rewrite changes the answer:

```sql
SELECT
    COUNT(*) FILTER (WHERE COALESCE(u.location, '') = '') AS coalesce_version,
    COUNT(*) FILTER (WHERE u.location = '' OR u.location IS NULL) AS or_version,
    COUNT(*) FILTER (WHERE u.location IS NULL) AS is_null_only
FROM public.users AS u;
```

182,746, 182,746 and 167,796. The 14,950 users with an empty location are the difference.

```sql
DROP INDEX public.users_displayname_pattern; /*If you're following along*/
```

`ILIKE`, on a new table of 200,000 names and not the Stack Overflow database. The index has the pattern operator class, so a prefix `LIKE` can use it:

```sql
CREATE TABLE
    public.people
(
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    displayname text NOT NULL
);

INSERT INTO
    public.people
(
    displayname
)
SELECT
    (ARRAY['Jon', 'jon', 'JON', 'Erik', 'Sam', '123 Main', 'Ann', 'Bob', 'Cy', 'Dee'])[1 + (g.i % 10)]
    || ' '
    || CAST(g.i AS text)
FROM GENERATE_SERIES(1, 200000) AS g(i);

CREATE INDEX
    people_displayname_pattern
ON public.people
    (displayname text_pattern_ops);

VACUUM ANALYZE public.people;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS people
FROM public.people AS p
WHERE p.displayname LIKE 'Jon 1999%';

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS people
FROM public.people AS p
WHERE p.displayname ILIKE 'Jon 1999%';

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS people
FROM public.people AS p
WHERE p.displayname ILIKE '123 Main 1999%';
```

- `LIKE 'Jon 1999%'` put the prefix under `Index Cond` and read 4 buffers for 11 rows.
- `ILIKE 'Jon 1999%'` got a Seq Scan, 1,099 buffers, with the pattern under `Filter`. It found 33 rows, because it also matches `jon` and `JON`.
- `ILIKE '123 Main 1999%'` got an `Index Cond`, but only on `'123 '`, the characters before the first letter. It read 80 buffers and threw away 19,989 entries to keep 11.

An index on the lowercased column, searched with a lowercased value, covers every case of the name:

```sql
CREATE INDEX
    people_displayname_lower
ON public.people
    (LOWER(displayname) text_pattern_ops);

ANALYZE public.people;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS people
FROM public.people AS p
WHERE LOWER(p.displayname) LIKE 'jon 1999%';
```

The same 33 rows, with the prefix under `Index Cond`, in 9 buffers. Results were the same on **Postgres 19** and **18**.

```sql
DROP TABLE public.people; /*If you're following along*/
```
