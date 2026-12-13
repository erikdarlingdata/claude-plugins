# Locks last as long as the transaction: evidence

The card: [Locks last as long as the transaction](../cards/locks-last-as-long-as-the-transaction.md)

Two rows, two sessions. In the first, delete a row and leave the transaction open:

```sql
CREATE TABLE
    public.two_rows
(
    id smallint PRIMARY KEY,
    name varchar(10) NOT NULL
);

INSERT INTO
    public.two_rows
(
    id,
    name
)
VALUES
    (1, 'one'),
    (2, 'two');

/*Session 1*/
BEGIN;

DELETE FROM
    public.two_rows
WHERE id = 1;

/*Once you're done with session 2:
ROLLBACK;
*/
```

In the second, read both rows, then try to change them:

```sql
/*Session 2*/
SELECT
    tr.id,
    tr.name
FROM public.two_rows AS tr
WHERE tr.id = 1; /*Returns 'one' right away*/

/*Scans past row 1, and doesn't wait on it*/
UPDATE
    public.two_rows
SET
    name = 'two'
WHERE name = 'two';

SET lock_timeout = '2s';

/*Waits on session 1, then gives up*/
UPDATE
    public.two_rows
SET
    name = 'uno'
WHERE id = 1;
```

The read of row 1 returned the last committed version in under 1 ms. The UPDATE on `name` has no index to use, so it scanned the table and passed row 1, but its committed version says `one`, so it never qualified and never waited. Postgres only waits on a locked row that matches the WHERE clause. The UPDATE of row 1 waited 2 seconds and failed with `canceling statement due to lock timeout`, `waiting for ShareLock on transaction ...`.

To see who's waiting on whom while it happens, from a third session:

```sql
SELECT
    a.pid,
    PG_BLOCKING_PIDS(a.pid) AS blocked_by,
    a.wait_event_type,
    a.state,
    NOW() - a.xact_start AS transaction_age,
    a.query
FROM pg_stat_activity AS a
WHERE a.datname = CURRENT_DATABASE()
ORDER BY
    a.xact_start;
```

And the escalation that doesn't happen:

```sql
BEGIN;

UPDATE
    public.users
SET
    views = views
WHERE id <= 50000;

SELECT
    l.locktype,
    l.mode,
    COUNT(*) AS locks
FROM pg_locks AS l
WHERE l.pid = PG_BACKEND_PID()
GROUP BY
    l.locktype,
    l.mode;

ROLLBACK;
```

20,451 rows updated, and nine locks: one `RowExclusiveLock` each for the table and each of its indexes (five here), the transaction's own locks, and an `AccessShareLock` from the query on `pg_locks`. Each row records the locking transaction in its own header, and a session that wants the row waits on that transaction.

```sql
/*Session 1*/
ROLLBACK;

DROP TABLE public.two_rows; /*If you're following along*/
```
