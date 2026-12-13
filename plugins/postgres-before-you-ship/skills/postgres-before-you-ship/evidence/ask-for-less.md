# Ask for less: evidence

The card: [Ask for less](../cards/ask-for-less.md)

On the Stack Overflow 2010 database. A covering index for a query on `reputation`:

```sql
CREATE INDEX
    users_reputation_id
ON public.users
    (reputation)
INCLUDE
    (id);

VACUUM ANALYZE public.users;
```

Ask for the two columns it holds, then for all of them:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    u.id,
    u.reputation
FROM public.users AS u
WHERE u.reputation >= 10000;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    u.*
FROM public.users AS u
WHERE u.reputation >= 10000;
```

The first is an index-only scan: 43 buffers for 14,245 users, with 0 heap fetches. The second can't be. It reads the index, then 4,615 table pages, 4,654 buffers in all. The `VACUUM` matters too: an index-only scan skips only the table pages that the visibility map marks all-visible.

Now width after the read. Sort 26,111 posts by score, with three columns and then with all of them:

```sql
SHOW work_mem;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    p.id,
    p.creationdate,
    p.score
FROM public.posts AS p
WHERE p.id <= 50000
ORDER BY
    p.score DESC;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    p.*
FROM public.posts AS p
WHERE p.id <= 50000
ORDER BY
    p.score DESC;
```

The sort's memory comes from `work_mem`, which is 4 MB by default (`SHOW work_mem`). Three columns sorted in memory, in 1,788 kB (1.8 MB). Every column made the sort spill: an external merge on disk, about 18 MB across two processes, on **Postgres 19** and **18**.

Postgres estimates width from statistics on what's in a column (`avg_width` in `pg_stats`), not from its declared size. `title` is a `varchar(250)` that averages 51 bytes, and 51 is what the planner uses.

The bytes also go to the client. `SERIALIZE` (**Postgres 17** and later) measures them:

```sql
EXPLAIN (ANALYZE, BUFFERS, SERIALIZE)
SELECT
    p.id,
    p.score
FROM public.posts AS p
WHERE p.owneruserid = 22656;

EXPLAIN (ANALYZE, BUFFERS, SERIALIZE)
SELECT
    p.*
FROM public.posts AS p
WHERE p.owneruserid = 22656;
```

Both read the same 11,052 table buffers for 11,303 posts. Two columns came to 200 kB of output. Every column came to 11,352 kB, plus 334 buffers from [TOAST](https://www.postgresql.org/docs/current/storage-toast.html), where Postgres keeps large values out of the row.

Most of that text was never in TOAST, though. Postgres moves values out only when a row is still wider than about 2 KB after compressing them:

```sql
SELECT
    COUNT(*) AS posts,
    COUNT(*) FILTER (WHERE PG_COLUMN_TOAST_CHUNK_ID(p.body) IS NOT NULL) AS body_in_toast /*Postgres 17*/
FROM public.posts AS p;
```

64,531 of 3,680,688 post bodies are in TOAST. The rest sit in the row, which is why `posts` is 2.8 GB of table, and every scan of it reads them, whatever the query selects.

```sql
DROP INDEX public.users_reputation_id; /*If you're following along*/
```
