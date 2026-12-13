# Pick the index type: evidence

The card: [Pick the index type](../cards/pick-the-index-type.md)

On the Stack Overflow 2010 database. Trigrams for searching inside titles. First, with only the existing B-tree on `title`, and its size:

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.posts_title')) AS btree_size;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.title ILIKE '%postgres%';
```

The B-tree was 96 to 109 MB (96 MB on **Postgres 19** after a rebuild, 109 MB on **Postgres 18**). The query matched 2,098 titles by reading every entry of it, a Parallel Index Only Scan with 989,000 buffer hits in all, in 630 to 780 ms. Then the trigram index, with `\timing` on for the build:

```sql
CREATE INDEX
    posts_title_trgm
ON public.posts
USING gin
    (title gin_trgm_ops);

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.title ILIKE '%postgres%';

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.posts_title_trgm')) AS trgm_size;

DROP INDEX public.posts_title_trgm; /*If you're following along*/
```

The build took 12 to 13 seconds and the index was 143 MB. The query used a Bitmap Index Scan on the trigram index. It took 30 to 36 ms the first time and about 5.5 ms warm.

Full text, as an expression index the query has to repeat exactly:

```sql
CREATE INDEX
    posts_title_fts
ON public.posts
USING gin
    (TO_TSVECTOR('english', COALESCE(title, '')));

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE TO_TSVECTOR('english', COALESCE(p.title, '')) @@ TO_TSQUERY('english', 'postgres');
```

The build took 8.5 to 8.8 seconds, and the query used a Bitmap Index Scan on the expression index in 7 to 11 ms. The `COALESCE` is part of the expression. A query written as `TO_TSVECTOR('english', p.title)` is a different expression, can't use this index, and fell back to scanning the B-tree on `title`. Counting what each kind of search matched:

```sql
SELECT
    COUNT(*) FILTER
    (
        WHERE TO_TSVECTOR('english', COALESCE(p.title, '')) @@ TO_TSQUERY('english', 'postgres')
    ) AS full_text,
    COUNT(*) FILTER
    (
        WHERE p.title ILIKE '%postgres%'
    ) AS ilike
FROM public.posts AS p;

DROP INDEX public.posts_title_fts; /*If you're following along*/
```

Full text matched 622 titles and `ILIKE` matched 2,098, because full text matches words and `postgresql` is another word.

No overlapping bookings, with GiST. `btree_gist` lets the plain equality on `room_id` share the index with the range:

```sql
CREATE EXTENSION IF NOT EXISTS btree_gist;

CREATE TABLE
    public.room_bookings
(
    room_id integer NOT NULL,
    during tstzrange NOT NULL,
    EXCLUDE USING gist
    (
        room_id WITH =,
        during WITH &&
    )
);

INSERT INTO
    public.room_bookings
VALUES
    (1, TSTZRANGE('2026-12-14 09:00+00', '2026-12-14 10:00+00'));

/*Fails: overlaps the first*/
INSERT INTO
    public.room_bookings
VALUES
    (1, TSTZRANGE('2026-12-14 09:30+00', '2026-12-14 10:30+00'));

DROP TABLE public.room_bookings; /*If you're following along*/

DROP EXTENSION btree_gist; /*If you added them*/

DROP EXTENSION pg_trgm;
```

A range like `[09:00, 10:00)` includes its start and not its end, which is why a booking from 10:00 to 11:00 doesn't overlap it.
