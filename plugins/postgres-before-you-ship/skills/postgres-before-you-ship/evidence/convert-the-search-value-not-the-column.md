# Convert the search value, not the column: evidence

The card: [Convert the search value, not the column](../cards/convert-the-search-value-not-the-column.md)

On the Stack Overflow 2010 database, where `posts.creationdate` is a `timestamp` holding UTC. Add an index on it:

```sql
CREATE INDEX
    posts_creationdate
ON public.posts
    (creationdate);

ANALYZE public.posts;
```

```sql
/*Posts created on March 15, 2009*/

/*Math on the column*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE DATE_TRUNC('day', p.creationdate) = CAST('2009-03-15' AS timestamp);

/*The same question as a range*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.creationdate >= CAST('2009-03-15' AS timestamp)
AND   p.creationdate < CAST('2009-03-16' AS timestamp);
```

On **Postgres 19**, the `DATE_TRUNC` version read the whole `creationdate` index in parallel and filtered it, 11,434 buffers, to count 1,439 posts in about 260 ms. The range went straight to them: 10 buffers, 0.3 ms.

Time zones. The posts are in UTC, and someone wants a day in New York time:

```sql
/*Converting the column: every row, every time*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE (p.creationdate AT TIME ZONE 'UTC') AT TIME ZONE 'America/New_York' >= CAST('2009-03-15' AS timestamp)
AND   (p.creationdate AT TIME ZONE 'UTC') AT TIME ZONE 'America/New_York' < CAST('2009-03-16' AS timestamp);

/*Converting the search values: twice, once each*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS posts
FROM public.posts AS p
WHERE p.creationdate >= (CAST('2009-03-15' AS timestamp) AT TIME ZONE 'America/New_York') AT TIME ZONE 'UTC'
AND   p.creationdate < (CAST('2009-03-16' AS timestamp) AT TIME ZONE 'America/New_York') AT TIME ZONE 'UTC';
```

Converting the column read the whole index and ran both conversions on all 3.68 million rows: 1.2 to 1.4 seconds across three processes. Converting the search values turned them into `Index Cond: ((creationdate >= '2009-03-15 04:00:00') AND (creationdate < '2009-03-16 04:00:00'))`, 10 buffers and 0.25 ms, for the same 1,546 posts.

The first `AT TIME ZONE` reads a `timestamp` as local time in New York and returns a `timestamptz`. The second turns that back into a UTC [timestamp](https://www.postgresql.org/docs/current/functions-datetime.html#FUNCTIONS-DATETIME-ZONECONVERT) to match the column. A `timestamptz` column skips the second step.

Ranges:

```sql
SELECT
    COUNT(*) FILTER (WHERE p.creationdate BETWEEN CAST('2009-02-25' AS timestamp) AND CAST('2009-02-25 23:59:59' AS timestamp)) AS between_version,
    COUNT(*) FILTER (WHERE p.creationdate >= CAST('2009-02-25' AS timestamp) AND p.creationdate < CAST('2009-02-26' AS timestamp)) AS half_open
FROM public.posts AS p;
```

3,305 and 3,306. Post 588497 was created at 23:59:59.913, after the last whole second `BETWEEN` asked for. `timestamp` stores microseconds, so there's always time left after `23:59:59`. 22 posts in this database were created in the last second of a day.

And the backfire row's fixed offset:

```sql
SELECT
    COUNT(*) FILTER (WHERE p.creationdate >= CAST('2009-07-15' AS timestamp) + CAST('5 hours' AS interval) AND p.creationdate < CAST('2009-07-16' AS timestamp) + CAST('5 hours' AS interval)) AS fixed_offset,
    COUNT(*) FILTER (WHERE p.creationdate >= (CAST('2009-07-15' AS timestamp) AT TIME ZONE 'America/New_York') AT TIME ZONE 'UTC' AND p.creationdate < (CAST('2009-07-16' AS timestamp) AT TIME ZONE 'America/New_York') AT TIME ZONE 'UTC') AS at_time_zone
FROM public.posts AS p;
```

4,905 and 4,904, which looks close enough until you check which posts. In July, New York is four hours behind UTC, so the day starts at 04:00 UTC. The fixed offset skipped the 117 posts from 04:00 to 05:00 on July 15 and picked up 118 from the same hour on July 16.

```sql
DROP INDEX public.posts_creationdate; /*If you're following along*/
```
