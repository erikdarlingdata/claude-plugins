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

`max_connections` comes back as 100 on a default install, and `superuser_reserved_connections` as 3, so ordinary roles get 97 of them. To see it, create a role and open connections as that role until one fails:

```sql
CREATE ROLE app LOGIN PASSWORD 'changeme';
```

```python
import psycopg

connections = []

try:
    for i in range(1, 120):
        connections.append(psycopg.connect("host=127.0.0.1 user=app password=changeme dbname=postgres"))
except Exception as e:
    print("failed at", i, str(e).strip())

for c in connections:
    c.close()
```

The 98th connection failed with `remaining connection slots are reserved for roles with the SUPERUSER attribute`, on **Postgres 19** and **18** alike.

A pile of `idle` connections is memory and process slots spent on nothing, and the sign that a pooler belongs in front of the database.

To see what a pooler does to session state, the test ran **PgBouncer 1.26** (1.26.1) in front of the server, in transaction mode, with one server connection. These are the settings that matter in `pgbouncer.ini`:

```ini
[databases]
pooltest = host=127.0.0.1 port=5432 dbname=pooltest user=postgres

[pgbouncer]
listen_port = 6432
auth_type = scram-sha-256
auth_file = /etc/pgbouncer/userlist.txt
pool_mode = transaction
default_pool_size = 1
max_client_conn = 100
max_prepared_statements = 0
```

`max_client_conn` is the number of clients PgBouncer accepts, and 100 is its default. `max_prepared_statements` is the setting that lets PgBouncer track protocol-level prepared statements across server connections. It was added in PgBouncer 1.21, and 0 turns it off. The test ran once with 0 and once with `max_prepared_statements` at 200.

Two autocommit clients connected through the pooler, using a small `public.users` table of 5,000 rows in a database called `pooltest`:

```python
import psycopg

dsn = "host=127.0.0.1 port=6432 user=postgres dbname=pooltest"
a = psycopg.connect(dsn, autocommit=True)
b = psycopg.connect(dsn, autocommit=True)

print(a.execute("SELECT pg_backend_pid()").fetchone()[0], b.execute("SELECT pg_backend_pid()").fetchone()[0])

a.execute("SET work_mem = '1GB'")
print(b.execute("SHOW work_mem").fetchone()[0])
a.execute("RESET work_mem")

a.execute("CREATE TEMPORARY TABLE a_scratch (i integer)")
a.execute("INSERT INTO a_scratch VALUES (1), (2)")
print(b.execute("SELECT COUNT(*) FROM a_scratch").fetchone()[0])
a.execute("DROP TABLE a_scratch")

print(a.execute("SELECT pg_try_advisory_lock(42)").fetchone()[0])
print(b.execute("SELECT pg_try_advisory_lock(42)").fetchone()[0])
a.execute("SELECT pg_advisory_unlock_all()")

a.execute("SET statement_timeout = '50ms'")
try:
    b.execute("SELECT pg_sleep(0.2)")
except Exception as e:
    print(type(e).__name__, str(e).splitlines()[0])
a.execute("RESET statement_timeout")

for c in (a, b):
    for i in range(8):
        c.execute("SELECT COUNT(*) FROM public.users AS u WHERE u.reputation > %s", (100000 + i,)).fetchone()
```

Both clients reported the same backend process ID, so they shared one server connection. Client `b` saw `1GB` for `work_mem` after client `a` set it, counted 2 rows in client `a`'s temporary table, and got `true` for advisory lock 42 while client `a` held it. Client `a` set `statement_timeout` to 50 ms, and client `b`'s `pg_sleep(0.2)` was cancelled with `canceling statement due to statement timeout`. The setting belonged to the server connection, not to the client that set it.

The last loop runs one parameterized query 8 times on each client, and psycopg prepares it on the sixth run. With `max_prepared_statements = 0` it failed with `prepared statement "_pg3_0" already exists`, because both clients asked the one server connection to prepare a statement of the same name. With `max_prepared_statements = 200` the loop ran without an error. The results were the same on **Postgres 19** and **18**.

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

```sql
DROP ROLE app; /*If you're following along*/
```
