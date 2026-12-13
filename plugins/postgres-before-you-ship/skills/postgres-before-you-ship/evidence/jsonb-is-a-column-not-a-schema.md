# jsonb is a column, not a schema: evidence

The card: [jsonb is a column, not a schema](../cards/jsonb-is-a-column-not-a-schema.md)

On the Stack Overflow 2010 database, the users as documents, with reputation also kept as a real column. Users with more than 100,000 reputation also get a `vip` key, for a key-exists test later:

```sql
CREATE TABLE
    public.user_docs
AS
SELECT
    u.id,
    u.reputation,
    JSONB_BUILD_OBJECT
    (
        'name', u.displayname,
        'location', u.location,
        'reputation', u.reputation,
        'views', u.views,
        'website', u.websiteurl
    ) ||
    CASE
        WHEN u.reputation > 100000
        THEN CAST('{"vip": true}' AS jsonb)
        ELSE CAST('{}' AS jsonb)
    END AS doc
FROM public.users AS u;

CREATE INDEX
    user_docs_reputation
ON public.user_docs
    (reputation);

CREATE INDEX
    user_docs_gin
ON public.user_docs
USING gin
    (doc);

VACUUM ANALYZE public.user_docs;
```

Three ways to ask about the document, and one about the column:

```sql
/*Uses the GIN index*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS users
FROM public.user_docs AS d
WHERE d.doc @> '{"location": "Germany"}';

/*Scans*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS users
FROM public.user_docs AS d
WHERE d.doc->>'location' = 'Germany';

/*Scans*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS users
FROM public.user_docs AS d
WHERE CAST(d.doc->>'reputation' AS integer) > 100000;

/*Index Only Scan*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS users
FROM public.user_docs AS d
WHERE d.reputation > 100000;
```

The table held 298,611 user documents. Both containment and `->>` found the same 1,629 users in Germany. Containment through GIN took 2.1 to 7.6 ms. The `->>` version was a Parallel Seq Scan over about 5,900 buffers in 36 ms, and the planner estimated about 1,500 rows for it, a fixed share of the table whatever the value, because there are no statistics inside the document. The cast to `integer` was a Seq Scan too, 42 ms. The real column with a B-tree was an Index Only Scan, 6 buffers and 0.13 ms. Results were the same on **Postgres 19** and **18**.

The GIN index above is the default `jsonb_ops`. The other flavor, `jsonb_path_ops`, is smaller, and it doesn't support key-exists. With the `jsonb_ops` index in place, the key test first:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS users
FROM public.user_docs AS d
WHERE d.doc ? 'vip';

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.user_docs_gin')) AS jsonb_ops;

CREATE INDEX
    user_docs_gin_path
ON public.user_docs
USING gin
    (doc jsonb_path_ops);

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.user_docs_gin_path')) AS jsonb_path_ops;

DROP INDEX public.user_docs_gin;

/*Containment, on jsonb_path_ops*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS users
FROM public.user_docs AS d
WHERE d.doc @> '{"location": "Germany"}';

/*Key exists, on jsonb_path_ops*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS users
FROM public.user_docs AS d
WHERE d.doc ? 'vip';
```

The 803 users with the `vip` key came from a Bitmap Index Scan on the `jsonb_ops` index. The `jsonb_ops` index was 30 MB and the `jsonb_path_ops` one 22 MB. With only `jsonb_path_ops`, containment still used the index, in 1,383 to 1,396 buffers and 2.1 to 2.5 ms, but the key-exists query was a Parallel Seq Scan.

If a field has to stay in the document, an expression index on it serves equality, ranges, and sorting, and brings statistics with it:

```sql
CREATE INDEX
    user_docs_location
ON public.user_docs
    ((doc->>'location'));

DROP TABLE public.user_docs; /*If you're following along*/
```
