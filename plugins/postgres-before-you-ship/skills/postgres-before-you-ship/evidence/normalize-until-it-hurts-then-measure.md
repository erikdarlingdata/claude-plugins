# Normalize until it hurts, then measure: evidence

The card: [Normalize until it hurts, then measure](../cards/normalize-until-it-hurts-then-measure.md)

On the Stack Overflow 2010 database. One row per post and tag, built from the packed string:

```sql
CREATE TABLE
    public.post_tags
AS
SELECT
    p.id AS post_id,
    t.tag
FROM public.posts AS p
CROSS JOIN LATERAL UNNEST
(
    STRING_TO_ARRAY(TRIM(BOTH '<>' FROM p.tags), '><')
) AS t(tag)
WHERE p.tags IS NOT NULL;

ALTER TABLE
    public.post_tags
ADD PRIMARY KEY
    (tag, post_id);

VACUUM ANALYZE public.post_tags;
```

3.1 million rows from 1.09 million questions. Then both searches:

```sql
/*The packed string*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.tags LIKE '%<postgresql>%';

/*The table*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.post_tags AS pt
WHERE pt.tag = 'postgresql';
```

The LIKE has a wildcard in front, so no B-tree can seek it. Postgres read the whole `posts_tags` index instead of the table, because it's smaller, and checked every entry. The table got an Index Only Scan on its primary key.

The packed string also has to be searched carefully. `LIKE '%postgresql%'`, without the angle brackets, found 3,432 posts, two more than the real count, because it also matches longer tags that contain the word.

A middle ground, if the list has to stay with the row: a `text[]` column with a GIN index, searched with `tag_list @> ARRAY['postgresql']`. In the test it read 3,000 buffers in 14 ms, between the other two.

```sql
DROP TABLE public.post_tags; /*If you're following along*/
```
