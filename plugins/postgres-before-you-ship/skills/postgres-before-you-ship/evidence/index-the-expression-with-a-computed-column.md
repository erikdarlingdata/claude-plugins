# Index the expression itself: evidence

The card: [Index the expression itself](../cards/index-the-expression-with-a-computed-column.md)

On the Stack Overflow 2010 database. First without an index on the expression:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    u.id,
    u.displayname
FROM public.users AS u
WHERE LOWER(u.displayname) = 'jon skeet';
```

That was a Parallel Seq Scan that read 5,400 to 6,500 buffers in 110 to 120 ms. Then the index on the expression:

```sql
CREATE INDEX
    users_lower_displayname
ON public.users
    (LOWER(displayname));

ANALYZE public.users;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    u.id,
    u.displayname
FROM public.users AS u
WHERE LOWER(u.displayname) = 'jon skeet';

/*The expression's own statistics*/
SELECT
    s.attname,
    s.n_distinct
FROM pg_stats AS s
WHERE s.tablename = 'users_lower_displayname';

DROP INDEX public.users_lower_displayname; /*If you're following along*/
```

A Bitmap Index Scan on the new index, one row, 4 buffers in under 0.1 ms. `pg_stats` lists the index under its own name, with a column called `lower`.

The two-column version needs an extra set of parentheses around the expression. First the table, with 1,000,000 tickets and 2,000 of them open more than a day, and the count with no index:

```sql
CREATE TABLE
    public.tickets
(
    id integer PRIMARY KEY,
    opened timestamp NOT NULL,
    closed timestamp NOT NULL,
    filler char(100) NOT NULL DEFAULT 'x'
);

INSERT INTO
    public.tickets
SELECT
    g.i,
    CAST('2024-01-01' AS timestamp) + MAKE_INTERVAL(mins => g.i),
    CAST('2024-01-01' AS timestamp) + MAKE_INTERVAL(mins => g.i)
        + MAKE_INTERVAL(mins => CASE WHEN g.i % 500 = 0 THEN 3000 ELSE g.i % 600 END),
    'x'
FROM GENERATE_SERIES(1, 1000000) AS g(i);

VACUUM (ANALYZE) public.tickets;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS long_tickets
FROM public.tickets AS t
WHERE t.closed - t.opened > CAST('1 day' AS interval);
```

That was a Seq Scan, 73 to 83 ms. Then the index:

```sql
CREATE INDEX
    tickets_duration
ON public.tickets
    ((closed - opened));

ANALYZE public.tickets;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS long_tickets
FROM public.tickets AS t
WHERE t.closed - t.opened > CAST('1 day' AS interval);

DROP TABLE public.tickets; /*If you're following along*/
```

The count came back through a Bitmap Index Scan in 7 to 10 ms.
