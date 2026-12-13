# Widen before you add: evidence

The card: [Widen before you add](../cards/widen-before-you-add.md)

On the Stack Overflow 2010 database, which ships with an index on `posts (owneruserid)`, 29 MB:

```sql
SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.posts_owneruserid')) AS narrow;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    p.id,
    p.creationdate,
    p.score
FROM public.posts AS p
WHERE p.owneruserid = 22656
ORDER BY
    p.creationdate DESC
LIMIT 10;
```

An Index Scan on `posts_owneruserid` returned all 11,303 posts, and a top-N sort kept 10. It took about 11,000 buffers. To see what writes cost, insert 263,051 posts (a copy of the posts with an `id` up to 400,000) inside a transaction, and roll it back. Vacuum afterward, so the table is clean for the next test:

```sql
BEGIN;

EXPLAIN (ANALYZE, WAL)
INSERT INTO
    public.posts
(
    id,
    posttypeid,
    creationdate,
    score,
    owneruserid
)
SELECT
    p.id + 50000000,
    p.posttypeid,
    p.creationdate,
    p.score,
    p.owneruserid
FROM public.posts AS p
WHERE p.id <= 400000;

ROLLBACK;

VACUUM (ANALYZE) public.posts;
```

That wrote about 2.16 million WAL records with only the narrow index. Counting the user's posts, which the narrow index answers on its own:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.owneruserid = 22656;
```

An Index Only Scan, 27 buffers. Widen the index by building the new one, then dropping the old one, both without blocking writes. Build the wide one first and keep the narrow one for a moment, so both can be measured:

```sql
CREATE INDEX CONCURRENTLY
    posts_owneruserid_creationdate
ON public.posts
    (owneruserid, creationdate);

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.posts_owneruserid_creationdate')) AS wide;
```

The new index was 111 MB, nearly four times the narrow one, because B-tree deduplication squeezes the repeated `owneruserid` values in the narrow index and can't when every entry is different. Run the latest-10 query again:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    p.id,
    p.creationdate,
    p.score
FROM public.posts AS p
WHERE p.owneruserid = 22656
ORDER BY
    p.creationdate DESC
LIMIT 10;
```

An Index Scan Backward on the new index, which stops after 10 rows, in 13 buffers and hundredths of a millisecond. Anything that filtered on `owneruserid` alone uses the new index's leading column. With both indexes in place, run the insert again, then drop the old one and run the count and the insert a third time:

```sql
BEGIN;

EXPLAIN (ANALYZE, WAL)
INSERT INTO
    public.posts
(
    id,
    posttypeid,
    creationdate,
    score,
    owneruserid
)
SELECT
    p.id + 50000000,
    p.posttypeid,
    p.creationdate,
    p.score,
    p.owneruserid
FROM public.posts AS p
WHERE p.id <= 400000;

ROLLBACK;

VACUUM (ANALYZE) public.posts;
```

```sql
DROP INDEX CONCURRENTLY public.posts_owneruserid;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.owneruserid = 22656;

BEGIN;

EXPLAIN (ANALYZE, WAL)
INSERT INTO
    public.posts
(
    id,
    posttypeid,
    creationdate,
    score,
    owneruserid
)
SELECT
    p.id + 50000000,
    p.posttypeid,
    p.creationdate,
    p.score,
    p.owneruserid
FROM public.posts AS p
WHERE p.id <= 400000;

ROLLBACK;

VACUUM (ANALYZE) public.posts;
```

The insert wrote about 2.44 million WAL records with both indexes, and about 2.19 million with the wide one in its place. The count read 65 buffers from the wide index, against 27 from the narrow one, still about 1 to 3 ms.

Check the wide index's size again:

```sql
SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.posts_owneruserid_creationdate')) AS wide_after_inserts;
```

It was 127 MB. The sizes depend on when you measure: the narrow index was 29 MB before any insert and the wide one 111 MB right after the build, and the rolled-back inserts left both bigger.

To put things back the way the database shipped:

```sql
CREATE INDEX CONCURRENTLY
    posts_owneruserid
ON public.posts
    (owneruserid);

DROP INDEX CONCURRENTLY public.posts_owneruserid_creationdate;

VACUUM (ANALYZE) public.posts; /*If you're following along*/
```
