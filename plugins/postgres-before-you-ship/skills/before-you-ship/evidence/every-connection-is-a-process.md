# Every connection is a process: evidence

The card: [Every connection is a process](../cards/every-connection-is-a-process.md)

How many connections there are, and what they're doing:

```sql
SELECT
    a.state,
    COUNT(*) AS connections,
    MAX(NOW() - a.state_change) AS longest_in_state
FROM pg_stat_activity AS a
WHERE a.backend_type = 'client backend'
GROUP BY
    a.state
ORDER BY
    connections DESC;

SHOW max_connections;
```

A pile of `idle` connections is memory and process slots spent on nothing, and the sign that a pooler belongs in front of the database.

Settings that stay inside a transaction, so they're safe behind a transaction-mode pooler:

```sql
BEGIN;

SET LOCAL statement_timeout = '5s';
SET LOCAL work_mem = '256MB';

/*The query that needs them*/

COMMIT; /*Both settings end here*/
```

And the advisory lock that ends with the transaction instead of the session:

```sql
BEGIN;

SELECT
    PG_ADVISORY_XACT_LOCK(42);

/*Work that needs the lock*/

COMMIT;
```
