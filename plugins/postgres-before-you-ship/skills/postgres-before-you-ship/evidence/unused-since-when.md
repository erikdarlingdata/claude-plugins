# Unused since when?: evidence

The card: [Unused since when?](../cards/unused-since-when.md)

When the counts started, database-wide, and when the server last started:

```sql
SELECT
    d.stats_reset,
    PG_POSTMASTER_START_TIME() AS server_started
FROM pg_stat_database AS d
WHERE d.datname = CURRENT_DATABASE();
```

A NULL `stats_reset` means nobody has reset them since the database was created, or since the last crash wiped them. The server log has the crashes: look for `database system was not properly shut down`.

Per index, on **Postgres 19**:

```sql
SELECT
    s.indexrelname,
    s.idx_scan,
    s.last_idx_scan,
    s.stats_reset
FROM pg_stat_user_indexes AS s
WHERE s.relname = 'badges';
```

After `pg_stat_reset_single_table_counters()` on `pk_badges__id`, its count went from 10 to 0 and `stats_reset` showed the time it happened. On 18, drop `s.stats_reset` from the query.

What the counts do after a crash, a clean restart, and a `REINDEX`. This one needs a server you can kill, so run it on a throwaway one. A table with a primary key, and two lookups through it:

```sql
CREATE TABLE
    public.stats_demo
(
    id integer PRIMARY KEY,
    filler text
);

INSERT INTO
    public.stats_demo
(
    id,
    filler
)
SELECT
    g.i,
    'x'
FROM GENERATE_SERIES(1, 1000) AS g(i);

ANALYZE public.stats_demo;

SELECT
    d.filler
FROM public.stats_demo AS d
WHERE d.id = 1;

SELECT
    d.filler
FROM public.stats_demo AS d
WHERE d.id = 2;

SELECT
    s.indexrelname,
    s.idx_scan
FROM pg_stat_user_indexes AS s
WHERE s.relname = 'stats_demo'; /*idx_scan is 2*/
```

Now kill the server's process with `kill -9` (in Docker, `docker kill -s KILL`), start it again, and let crash recovery finish:

```sql
SELECT
    s.indexrelname,
    s.idx_scan
FROM pg_stat_user_indexes AS s
WHERE s.relname = 'stats_demo'; /*idx_scan is 0*/
```

One more lookup through the key took it to 1. Then a clean restart (`docker restart`, which shuts the server down normally):

```sql
SELECT
    s.indexrelname,
    s.idx_scan
FROM pg_stat_user_indexes AS s
WHERE s.relname = 'stats_demo'; /*idx_scan is still 1*/
```

Next, `REINDEX` on the key's index:

```sql
REINDEX INDEX CONCURRENTLY public.stats_demo_pkey;

SELECT
    s.indexrelname,
    s.idx_scan
FROM pg_stat_user_indexes AS s
WHERE s.relname = 'stats_demo'; /*idx_scan is still 1*/
```

The count survived the clean restart and the `REINDEX`, and only the crash wiped it. Dropping the key and adding it again built a new index, and its count started at 0:

```sql
ALTER TABLE public.stats_demo DROP CONSTRAINT stats_demo_pkey;

ALTER TABLE public.stats_demo ADD PRIMARY KEY (id);

SELECT
    s.indexrelname,
    s.idx_scan
FROM pg_stat_user_indexes AS s
WHERE s.relname = 'stats_demo'; /*idx_scan is 0*/

DROP TABLE public.stats_demo; /*If you're following along*/
```

That was the same on **Postgres 19** and **Postgres 18**.
