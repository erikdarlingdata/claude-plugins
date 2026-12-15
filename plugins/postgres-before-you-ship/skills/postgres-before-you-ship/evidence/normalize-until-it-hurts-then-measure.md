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

The packed string found 3,430 posts tagged `postgresql`. The LIKE read every entry of the index on `tags`, 676,000 buffer hits in all, in 190 to 760 ms. The `post_tags` table counted the same 3,430 posts in 17 buffers and about 0.5 ms.

The index on `tags` that the LIKE read is 53 MB:

```sql
SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.posts_tags')) AS tags_index;
```

The LIKE has a wildcard in front, so no B-tree can seek it. Postgres read the whole `posts_tags` index instead of the table, because it's smaller, and checked every entry. The table got an Index Only Scan on its primary key.

The packed string also has to be searched carefully. `LIKE '%postgresql%'`, without the angle brackets, found 3,432 posts, two more than the real count, because it also matches longer tags that contain the word.

A middle ground, if the list has to stay with the row: a `text[]` column with a GIN index, searched with `tag_list @> ARRAY['postgresql']`. In the test it read 3,000 buffers in 14 ms, between the other two.

```sql
DROP TABLE public.post_tags; /*If you're following along*/
```

The backfire row's case, on a new table and not the Stack Overflow database: a million rows of two integers, which is as narrow as a tag table gets, with an index in each direction.

```sql
CREATE TABLE
    public.post_tags_ids
(
    post_id integer NOT NULL,
    tag_id integer NOT NULL
);

INSERT INTO
    public.post_tags_ids
SELECT
    g.i,
    1 + (g.i % 1000)
FROM GENERATE_SERIES(1, 1000000) AS g(i);

ALTER TABLE
    public.post_tags_ids
ADD PRIMARY KEY
    (tag_id, post_id);

CREATE INDEX
    post_tags_ids_post
ON public.post_tags_ids
    (post_id, tag_id);

VACUUM ANALYZE public.post_tags_ids;

CREATE EXTENSION IF NOT EXISTS pageinspect;

SELECT
    h.lp_len AS row_bytes,
    h.t_hoff AS header_bytes
FROM heap_page_items(get_raw_page('public.post_tags_ids', 0)) AS h
LIMIT 1;

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.post_tags_ids')) AS table_size,
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.post_tags_ids_pkey')) AS tag_first,
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.post_tags_ids_post')) AS post_first;
```

Each row is 32 bytes: a header of 24 and 8 bytes of integers. A million of them made a 35 MB table, and each index was 21 MB, one to find a tag's posts and one to find a post's tags. That is 77 MB to hold 8 MB of integers, the same on **Postgres 19** and **18**.

```sql
/*If you're following along*/
DROP TABLE public.post_tags_ids;

DROP EXTENSION pageinspect;
```
