# Postgres compresses values, not pages: evidence

The card: [Postgres compresses values, not pages](../cards/start-with-page-compression.md)

On the Stack Overflow 2010 database. TOAST starts when a row is bigger than about 2 kB, and 2,000 bytes is close enough to count the bodies that cross it. What's compressed, and how:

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

There were 3,680,688 post bodies, 196,137 of them over 2,000 bytes, and 225,397 were compressed in place on **Postgres 19** (224,400 on **18**). That's about 225,000 of 3.68 million, so about 94% of the bodies sat in the table uncompressed. The posts table was 2,715 MB (2,708 MB on 18), about 2.7 GB, and its TOAST table 185 MB (125 MB on 18).

To switch a column for new values, without rewriting anything:

```sql
ALTER TABLE
    public.posts
ALTER COLUMN
    body SET COMPRESSION lz4;
```

Existing values keep their old method until they're rewritten, so the change spreads only as the column's own values change. Set it back with `SET COMPRESSION DEFAULT`.

To see what a copy does, two tables with a different method each, and a copy of the bodies into the `lz4` one. The first table gets the bodies with `|| ''`, which makes Postgres build a new value and compress it with that column's method:

```sql
CREATE TABLE
    public.body_pglz
(
    id integer PRIMARY KEY,
    body text COMPRESSION pglz
);

CREATE TABLE
    public.body_lz4
(
    id integer PRIMARY KEY,
    body text COMPRESSION lz4
);

INSERT INTO
    public.body_pglz
(
    id,
    body
)
SELECT
    p.id,
    p.body || ''
FROM public.posts AS p;

INSERT INTO
    public.body_lz4
(
    id,
    body
)
SELECT
    b.id,
    b.body
FROM public.body_pglz AS b;

SELECT
    PG_COLUMN_COMPRESSION(b.body) AS method,
    COUNT(*) AS bodies
FROM public.body_lz4 AS b
GROUP BY
    PG_COLUMN_COMPRESSION(b.body);
```

The `INSERT ... SELECT` into the `lz4` column kept the old values as they were: 195,600 of them came out `pglz`, and only 536 were `lz4`. Those 536 had been stored uncompressed in the first table, so the copy compressed them with the new column's method. Same result on **Postgres 19** and **18**.

Now the same copy with `|| ''` into both, with `\timing` on, and then reading every body back:

```sql
TRUNCATE TABLE public.body_lz4;

INSERT INTO
    public.body_lz4
(
    id,
    body
)
SELECT
    p.id,
    p.body || ''
FROM public.posts AS p;

SELECT
    'pglz' AS method,
    PG_SIZE_PRETTY(PG_TOTAL_RELATION_SIZE('public.body_pglz')) AS total_size,
    COUNT(*) FILTER (WHERE PG_COLUMN_COMPRESSION(b.body) = 'pglz') AS compressed
FROM public.body_pglz AS b
UNION ALL
SELECT
    'lz4',
    PG_SIZE_PRETTY(PG_TOTAL_RELATION_SIZE('public.body_lz4')),
    COUNT(*) FILTER (WHERE PG_COLUMN_COMPRESSION(b.body) = 'lz4')
FROM public.body_lz4 AS b;

SELECT SUM(LENGTH(b.body)) FROM public.body_pglz AS b;

SELECT SUM(LENGTH(b.body)) FROM public.body_lz4 AS b;
```

Copying with `lz4` took 27 to 30 seconds, against 36 seconds with `pglz`. The `pglz` table was 2,591 MB with 195,600 compressed bodies, and the `lz4` table 2,635 MB with 196,136, which is 1.7% bigger. Reading every body back took 3.7 to 4.5 seconds with `lz4` and 4.8 to 6.5 with `pglz`. These timings moved around on a second machine: `lz4` copied faster in three passes of four, whichever copy ran second was 25 to 40% faster, and both tables read back in 2.3 to 2.8 seconds. Alternate the order and run it more than once before you trust a gap this size.

The index on `posts (owneruserid)`, with and without deduplication:

```sql
CREATE INDEX
    posts_owneruserid_nodedup
ON public.posts
    (owneruserid)
WITH
    (deduplicate_items = off);

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.posts_owneruserid')) AS with_dedup,
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.posts_owneruserid_nodedup')) AS without_dedup;
```

The deduplicated index was 29 MB freshly built, and 38 MB after rolled-back inserts had left dead entries in it, against 79 MB without deduplication.

```sql
DROP INDEX public.posts_owneruserid_nodedup;
DROP TABLE public.body_pglz, public.body_lz4;

ALTER TABLE
    public.posts
ALTER COLUMN
    body SET COMPRESSION DEFAULT; /*If you're following along*/
```
