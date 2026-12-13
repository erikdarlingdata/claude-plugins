# Widen before you add: evidence

The card: [Widen before you add](../cards/widen-before-you-add.md)

On the Stack Overflow 2010 database, which ships with an index on `posts (owneruserid)`:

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

An Index Scan on `posts_owneruserid` returned all 11,303 posts, and a top-N sort kept 10. Widen the index by building the new one, then dropping the old one, both without blocking writes:

```sql
CREATE INDEX CONCURRENTLY
    posts_owneruserid_creationdate
ON public.posts
    (owneruserid, creationdate);

DROP INDEX CONCURRENTLY public.posts_owneruserid;
```

Run the query again: an Index Scan Backward on the new index, which stops after 10 rows, in hundredths of a millisecond. Anything that filtered on `owneruserid` alone uses the new index's leading column.

To put things back the way the database shipped:

```sql
CREATE INDEX CONCURRENTLY
    posts_owneruserid
ON public.posts
    (owneruserid);

DROP INDEX CONCURRENTLY public.posts_owneruserid_creationdate;
```
