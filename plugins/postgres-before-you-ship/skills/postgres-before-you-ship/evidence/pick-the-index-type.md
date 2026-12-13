# Pick the index type: evidence

The card: [Pick the index type](../cards/pick-the-index-type.md)

On the Stack Overflow 2010 database. Trigrams for searching inside titles:

```sql
CREATE EXTENSION IF NOT EXISTS pg_trgm;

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

DROP INDEX public.posts_title_trgm; /*If you're following along*/
```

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

DROP INDEX public.posts_title_fts; /*If you're following along*/
```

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
