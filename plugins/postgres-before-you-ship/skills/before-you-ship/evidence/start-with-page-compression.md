# Postgres compresses values, not pages: evidence

The card: [Postgres compresses values, not pages](../cards/start-with-page-compression.md)

On the Stack Overflow 2010 database. What's compressed, and how:

```sql
SHOW default_toast_compression;

SELECT
    COUNT(*) AS bodies,
    COUNT(*) FILTER (WHERE OCTET_LENGTH(p.body) > 2000) AS over_2k,
    COUNT(*) FILTER (WHERE PG_COLUMN_COMPRESSION(p.body) IS NOT NULL) AS compressed
FROM public.posts AS p;

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.posts')) AS heap,
    PG_SIZE_PRETTY(PG_RELATION_SIZE(c.reltoastrelid)) AS toast
FROM pg_class AS c
WHERE c.oid = CAST('public.posts' AS regclass);
```

To switch a column for new values, without rewriting anything:

```sql
ALTER TABLE
    public.posts
ALTER COLUMN
    body SET COMPRESSION lz4;
```

Existing values keep their old method until they're rewritten, so the change spreads only as the column's own values change. Set it back with `SET COMPRESSION DEFAULT`.

```sql
ALTER TABLE
    public.posts
ALTER COLUMN
    body SET COMPRESSION DEFAULT; /*If you're following along*/
```
