# Key order decides the seek: evidence

The card: [Key order decides the seek](../cards/key-order-decides-the-seek.md)

On the Stack Overflow 2010 database. One day of posts, with three indexes to try, one at a time:

```sql
CREATE INDEX
    posts_type_created
ON public.posts
    (posttypeid, creationdate);

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.creationdate >= CAST('2010-06-01' AS timestamp)
AND   p.creationdate < CAST('2010-06-02' AS timestamp);

DROP INDEX public.posts_type_created;

/*Swap in (owneruserid, creationdate), then (creationdate)*/
```

Every plan is an Index Only Scan, and the line that tells them apart is `Index Searches`, which `EXPLAIN (ANALYZE)` shows on **Postgres 18** and later: 5 for the five post types, 1,206 for the owners, and 1 when the date leads. Results were the same on **Postgres 19** and **18**.

The 6,303 posts from that day took 21 buffers and about 1 ms with the index that leads with `creationdate`. With `creationdate` second behind `posttypeid`, skip scan needed 5 searches and 54 buffers. Behind `owneruserid`, it needed 1,206 searches and about 15,000 buffers, 63 to 135 ms, and the planner chose it anyway, with no setting changed.

The two-range version, with the two possible key orders:

```sql
CREATE INDEX
    posts_created_score
ON public.posts
    (creationdate, score);

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.score >= 50
AND   p.creationdate >= CAST('2010-06-01' AS timestamp)
AND   p.creationdate < CAST('2010-07-01' AS timestamp);

DROP INDEX public.posts_created_score;

CREATE INDEX
    posts_score_created
ON public.posts
    (score, creationdate);

/*Run the EXPLAIN again*/

DROP INDEX public.posts_score_created; /*If you're following along*/
```

With `(creationdate, score)` the scan searched once and read all of June's entries, in 680 buffers, to keep 3,421 posts. With `(score, creationdate)` it skip-scanned 88 distinct scores, in 1,026 buffers.

To see which filter narrows more before choosing, count them:

```sql
SELECT
    COUNT(*) FILTER (WHERE p.score >= 50) AS score_50,
    COUNT(*) FILTER
    (
        WHERE p.creationdate >= CAST('2010-06-01' AS timestamp)
        AND   p.creationdate < CAST('2010-07-01' AS timestamp)
    ) AS june,
    COUNT(*) FILTER
    (
        WHERE p.score >= 50
        AND   p.creationdate >= CAST('2010-06-01' AS timestamp)
        AND   p.creationdate < CAST('2010-07-01' AS timestamp)
    ) AS both_filters
FROM public.posts AS p;
```

98,539 posts have a score of 50 or more, 171,841 are from June, and 3,421 are both.

The cost row's test, on new tables and not the Stack Overflow database. Three copies of one table: one with an index that leads with the date, one with an index that leads with the owner, and one with no index. Each gets the same million rows, in date order, with a checkpoint first:

```sql
CREATE TABLE
    public.no_index
(
    created timestamptz NOT NULL,
    owner integer NOT NULL,
    pad text NOT NULL
);

CREATE TABLE
    public.date_first
(
    LIKE public.no_index
);

CREATE TABLE
    public.owner_first
(
    LIKE public.no_index
);

CREATE INDEX
    date_first_i
ON public.date_first
    (created, owner);

CREATE INDEX
    owner_first_i
ON public.owner_first
    (owner, created);

CHECKPOINT;

SELECT
    SETSEED(0.42);

EXPLAIN (ANALYZE, BUFFERS, WAL)
INSERT INTO
    public.date_first
SELECT
    CAST('2026-01-01' AS timestamptz) + g.i * INTERVAL '1 second',
    CAST(RANDOM() * 100000 AS integer),
    'xxxxxxxxxxxxxxxxxxxx'
FROM GENERATE_SERIES(1, 1000000) AS g(i);

CHECKPOINT;

SELECT
    SETSEED(0.42);

EXPLAIN (ANALYZE, BUFFERS, WAL)
INSERT INTO
    public.owner_first
SELECT
    CAST('2026-01-01' AS timestamptz) + g.i * INTERVAL '1 second',
    CAST(RANDOM() * 100000 AS integer),
    'xxxxxxxxxxxxxxxxxxxx'
FROM GENERATE_SERIES(1, 1000000) AS g(i);

CHECKPOINT;

SELECT
    SETSEED(0.42);

EXPLAIN (ANALYZE, BUFFERS, WAL)
INSERT INTO
    public.no_index
SELECT
    CAST('2026-01-01' AS timestamptz) + g.i * INTERVAL '1 second',
    CAST(RANDOM() * 100000 AS integer),
    'xxxxxxxxxxxxxxxxxxxx'
FROM GENERATE_SERIES(1, 1000000) AS g(i);
```

Then the size of each index and how full its leaf pages are:

```sql
CREATE EXTENSION IF NOT EXISTS pgstattuple;

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.date_first_i')) AS date_first_size,
    d.leaf_pages AS date_first_leaf_pages,
    d.avg_leaf_density AS date_first_density,
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.owner_first_i')) AS owner_first_size,
    o.leaf_pages AS owner_first_leaf_pages,
    o.avg_leaf_density AS owner_first_density
FROM pgstatindex('public.date_first_i') AS d
CROSS JOIN pgstatindex('public.owner_first_i') AS o;
```

Both indexes hold the same million entries. The one that leads with `created` took every new entry on its last page: 30 MB, 3,832 leaf pages, 89.88% full. The one that leads with `owner` took them all over the index, and its pages split as they filled: 38 MB, 4,865 leaf pages, 70.85% full. Rounded, that is 90% and 71%.

The `WAL` line of each `EXPLAIN` gives the rest. The table with no index wrote 88 million bytes of WAL. The one with the `created` index wrote 163 million and the one with the `owner` index 177 million, so the index's share was 75 million bytes against 89 million, about a fifth more. No checkpoint fell inside an insert, so full-page images played no part. The sizes and page counts were the same on **Postgres 19** and **18**, and the WAL figures round to the same numbers.

```sql
/*If you're following along*/
DROP TABLE public.no_index, public.date_first, public.owner_first;

DROP EXTENSION pgstattuple;
```
