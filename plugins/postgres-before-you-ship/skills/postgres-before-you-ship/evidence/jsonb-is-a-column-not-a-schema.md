# jsonb is a column, not a schema: evidence

The card: [jsonb is a column, not a schema](../cards/jsonb-is-a-column-not-a-schema.md)

On the Stack Overflow 2010 database, the users as documents, with reputation also kept as a real column:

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
        'views', u.views
    ) AS doc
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

Both containment and `->>` found the same 1,629 users in Germany. Results were the same on **Postgres 19** and **18**.

If a field has to stay in the document, an expression index on it serves equality, ranges, and sorting, and brings statistics with it:

```sql
CREATE INDEX
    user_docs_location
ON public.user_docs
    ((doc->>'location'));

DROP TABLE public.user_docs; /*If you're following along*/
```
