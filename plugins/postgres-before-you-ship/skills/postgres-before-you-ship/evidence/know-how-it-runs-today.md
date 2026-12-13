# Know how it runs today: evidence

The card: [Know how it runs today](../cards/know-how-it-runs-today.md)

On the Stack Overflow 2010 database. Check that the extension is there:

```sql
SHOW shared_preload_libraries;

CREATE EXTENSION IF NOT EXISTS pg_stat_statements;

SHOW pg_stat_statements.max; /*5000 entries by default*/

SHOW pg_stat_statements.track; /*top, so statements inside functions aren't counted*/
```

A prepared statement standing in for the app, counting votes for a post. There's no index on `votes.postid`, so each run reads the table, and there's a division by zero waiting in it for a second parameter of 0:

```sql
SELECT PG_STAT_STATEMENTS_RESET();

PREPARE
    vote_count(integer, integer)
AS
SELECT
    COUNT(*) AS votes
FROM public.votes AS v
WHERE v.postid = $1 / $2;

EXECUTE vote_count(4, 1);
EXECUTE vote_count(8, 1);
EXECUTE vote_count(9, 1);
EXECUTE vote_count(11, 1);
EXECUTE vote_count(13, 1);
EXECUTE vote_count(14, 1);
EXECUTE vote_count(16, 1);
EXECUTE vote_count(17, 1);

SET statement_timeout = '100ms';

EXECUTE vote_count(4, 1); /*Cancelled*/

RESET statement_timeout;

EXECUTE vote_count(4, 0); /*Division by zero*/

/*The same query, values typed in*/
SELECT
    COUNT(*) AS votes
FROM public.votes AS v
WHERE v.postid = 4 / 1;
```

Then the numbers:

```sql
SELECT
    s.queryid,
    s.calls,
    s.mean_exec_time,
    s.min_exec_time,
    s.max_exec_time,
    s.stddev_exec_time,
    s.rows,
    s.shared_blks_hit + s.shared_blks_read AS buffers,
    s.generic_plan_calls, /*Postgres 19*/
    s.custom_plan_calls, /*Postgres 19*/
    s.stats_since, /*Postgres 17*/
    s.query
FROM pg_stat_statements AS s
WHERE s.query LIKE '%public.votes%'
ORDER BY
    s.calls DESC;
```

Two rows came back. The prepared statement had 8 calls, from 254 to 294 ms, all custom plans. The timeout and the error are nowhere in it. The typed-in query is its own row, one call, with its text normalized to `WHERE v.postid = $1 / $2`, so it looks like the app's query and isn't. On **Postgres 18**, drop the two plan columns, and the rest came out the same.

A query that averages 300 ms and sometimes takes 30 seconds would have a `mean_exec_time` near 300, a `max_exec_time` near 30000, and a large `stddev_exec_time`. A query that always takes 2 seconds would have all three close together. The prepared statement here ran from 254 to 294 ms.

A parameter of another type makes its own entry. Here's the same statement with `bigint` parameters, and the typed-in query once more:

```sql
PREPARE
    vote_count_big(bigint, bigint)
AS
SELECT
    COUNT(*) AS votes
FROM public.votes AS v
WHERE v.postid = $1 / $2;

EXECUTE vote_count_big(4, 1);

SELECT
    s.queryid,
    s.calls,
    s.query
FROM pg_stat_statements AS s
WHERE s.query LIKE '%public.votes%'
ORDER BY
    s.query,
    s.queryid;
```

Three rows came back, each with its own `queryid`: the `integer` prepared statement, the `bigint` one, and the typed-in query. A `PREPARE` with `integer` parameters and psql's `\bind` with `CAST($1 AS integer)` shared the first row. The same went for `bigint` and `CAST($1 AS bigint)`, so the parameter's type is part of the entry's identity.

The server log had the other two runs: `ERROR: canceling statement due to statement timeout` and `ERROR: division by zero`, each followed by a `STATEMENT:` line. From psql, that's the `EXECUTE` with its values. From an app's driver, it's the query text with `$1` and `$2`, and `log_parameter_max_length_on_error` (0 by default) adds the values.

Because the totals never roll over on their own, copy them before you change anything:

```sql
CREATE TABLE
    public.statements_before
AS
SELECT
    NOW() AS taken_at,
    s.*
FROM pg_stat_statements AS s;
```

Then compare calls and total time since that snapshot, not since `stats_since`.

```sql
DEALLOCATE vote_count; /*If you're following along*/

DEALLOCATE vote_count_big;

DROP TABLE public.statements_before;
```
