# Long transactions keep dead rows around: evidence

The card: [Long transactions keep dead rows around](../cards/long-transactions-keep-dead-rows-around.md)

A table with a balance to fight over:

```sql
CREATE TABLE
    public.accounts
(
    id integer PRIMARY KEY,
    balance numeric(19, 2) NOT NULL,
    filler char(200) NOT NULL DEFAULT 'x'
);

INSERT INTO
    public.accounts
(
    id,
    balance
)
SELECT
    g.i,
    100
FROM GENERATE_SERIES(1, 100000) AS g(i);

VACUUM ANALYZE public.accounts;
```

Two sessions. In the first, change a balance and leave the transaction open:

```sql
/*Session 1*/
BEGIN;

UPDATE
    public.accounts
SET
    balance = 0
WHERE id = 1;
```

In the second, read it, then try to change it:

```sql
/*Session 2: returns 100.00 right away*/
SELECT
    a.balance
FROM public.accounts AS a
WHERE a.id = 1;

/*Session 2: waits for session 1*/
UPDATE
    public.accounts
SET
    balance = 1
WHERE id = 1;
```

With `\timing` on, the SELECT came back in 1 ms and the UPDATE waited 3 seconds, until session 1 was rolled back. The UPDATE then went through.

Readers don't wait, so reading first and writing later can lose a change. In session 1, read a balance in a transaction and keep the value:

```sql
/*Session 1*/
BEGIN;

SELECT
    a.balance
FROM public.accounts AS a
WHERE a.id = 2; /*returns 100.00*/
```

In session 2, subtract 10 and commit:

```sql
/*Session 2*/
UPDATE
    public.accounts
SET
    balance = balance - 10
WHERE id = 2;
```

Back in session 1, the application adds 5 to the 100.00 it read and writes the result:

```sql
/*Session 1*/
UPDATE
    public.accounts
SET
    balance = 105
WHERE id = 2;

COMMIT;
```

The final balance was 105.00, and the 10 was gone. `SET balance = balance + 5` would have given 95.00, and `SELECT ... FOR UPDATE` in session 1 would have made session 2 wait.

Now the cost. In session 1, open a `REPEATABLE READ` transaction that touches some other table, and leave it idle:

```sql
/*Session 1*/
BEGIN ISOLATION LEVEL REPEATABLE READ;

SELECT
    COUNT(*) AS badges
FROM public.badges AS b
WHERE b.id = 82946;
```

```sql
/*Session 2*/
UPDATE
    public.accounts
SET
    balance = balance + 1
WHERE id <= 50000;

VACUUM (VERBOSE) public.accounts;
```

Vacuum reported `149989 remain, 50000 are dead but not yet removable`. Commit session 1, run the `VACUUM` again, and it removed all 50,000. With the same test, a `READ COMMITTED` transaction that only read the badge let vacuum remove all 50,000 right away. One that updated the badge held them back like the `REPEATABLE READ` one did.

Finding the transactions that hold the line back:

```sql
SELECT
    a.pid,
    a.state,
    NOW() - a.xact_start AS open_for,
    a.backend_xid,
    a.backend_xmin,
    a.query
FROM pg_stat_activity AS a
WHERE a.backend_xid IS NOT NULL
OR    a.backend_xmin IS NOT NULL
ORDER BY
    a.xact_start;

SELECT
    s.slot_name,
    s.active,
    s.xmin,
    s.catalog_xmin
FROM pg_replication_slots AS s;
```

The first query lists itself too, because a running statement holds a snapshot. Look for the old `xact_start` with a state of `idle in transaction`. `idle_in_transaction_session_timeout` ends sessions that sit like that, and `transaction_timeout` (**Postgres 17** and later) caps a transaction's whole life.

```sql
DROP TABLE public.accounts; /*If you're following along*/
```
