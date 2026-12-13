# Transactions you didn't know you opened: evidence

The card: [Transactions you didn't know you opened](../cards/transactions-you-didn-t-know-you-opened.md)

A psycopg connection with its defaults, against the Stack Overflow 2010 database:

```python
import psycopg

conn = psycopg.connect("dbname=stackoverflow2010")

conn.execute(
    "SELECT u.displayname FROM public.users AS u WHERE u.id = 22656"
).fetchone()

print(conn.autocommit) # False, and the session is now idle in transaction
```

From another session:

```sql
SELECT
    a.pid,
    a.state,
    NOW() - a.xact_start AS transaction_age,
    a.backend_xid,
    a.backend_xmin,
    a.query AS last_query
FROM pg_stat_activity AS a
WHERE a.state LIKE 'idle in transaction%'
ORDER BY
    a.xact_start;
```

After the SELECT, the session was `idle in transaction` with no `backend_xid` and no `backend_xmin`: open, and still holding an `AccessShareLock` on users. After an UPDATE on the same connection, it had a `backend_xid`, and another session's update of that row waited on it. After an error, the state said `idle in transaction (aborted)`.

The same connection with the transaction said out loud:

```sql
conn = psycopg.connect("dbname=stackoverflow2010", autocommit=True)

with conn.transaction():
    conn.execute(
        "UPDATE public.users SET views = views + 1 WHERE id = %s", (22656,)
    )
# Committed here, or rolled back if the block raised
```

To stop sessions from sitting idle in a transaction for too long, set a timeout for the application's role rather than the whole server:

```sql
ALTER ROLE
    app_user
SET idle_in_transaction_session_timeout = '5min';
```
