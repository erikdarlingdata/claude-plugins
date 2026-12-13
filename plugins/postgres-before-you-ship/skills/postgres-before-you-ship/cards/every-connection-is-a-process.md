# Every connection is a process

Where it sits in the chart: A query > Closes its transactions > It reads data > An existing query > "Going through a connection pooler?" (PgBouncer, max_connections, and session state)

Postgres starts a separate operating system process for every connection, and that process keeps its own memory for as long as the connection stays open, busy or idle. `max_connections` defaults to 100, three of them held back for superusers, and an application that opens a connection per request, or a pool per app server, runs into it fast.

The usual answer is a connection pooler like PgBouncer in transaction mode, which lends one server connection to many clients, one transaction at a time. That works because, between transactions, nothing is supposed to carry over. Anything that does carry over, session settings, temp tables, advisory locks, now leaks from one client to the next.

## What it costs

A pooler to run, and code that keeps all of its state inside transactions: `SET LOCAL` instead of `SET`, in the same transaction as the query it's for, no temp tables that outlive a transaction, and transaction-level advisory locks instead of session-level ones.

## What it risks

Session state crossing between clients. Through PgBouncer 1.26 in transaction mode, with one server connection, two psycopg clients got the same backend process. Client A's `SET work_mem = '1GB'` showed up in client B's session. B read the temp table A created. B got advisory lock 42 while A still held it, because advisory locks belong to the server session, and both clients were it.

The worst one: A ran `SET statement_timeout = '50ms'`, and B's next query was cancelled with `canceling statement due to statement timeout`, in code that never set a timeout.

## How fast it works

Immediate, at the connection limit. Opening psycopg connections straight to Postgres as an app role, the 98th failed with `remaining connection slots are reserved for roles with the SUPERUSER attribute`, because three are kept for superusers. Through the pooler, up to its `max_client_conn` clients (100 by default) can share however many server connections you allow it.

## When it backfires

Prepared statements through an older pooler, or with the feature turned off. With PgBouncer's `max_prepared_statements = 0`, psycopg failed on its sixth run of a query, when it starts preparing them, with `prepared statement "_pg3_0" already exists`. With it set to 200, which PgBouncer supports from 1.21 on, the same runs worked.

That setting only covers the prepared statements a driver makes through the protocol. SQL `PREPARE`, `LISTEN`, and `WITH HOLD` cursors don't work in transaction mode at any setting, so code that needs them needs a session-mode pool or a direct connection. And `SET LOCAL` outside a transaction does nothing but warn, `SET LOCAL can only be used in transaction blocks`, so with autocommit on, a timeout set that way isn't set.

## Evidence

Demo code and measurements: [evidence/every-connection-is-a-process.md](../evidence/every-connection-is-a-process.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: max_connections](https://www.postgresql.org/docs/current/runtime-config-connection.html#GUC-MAX-CONNECTIONS)
- [PgBouncer documentation: Features (what transaction pooling breaks)](https://pgbouncer.org/features)
- [PostgreSQL documentation: Advisory Locks](https://www.postgresql.org/docs/current/explicit-locking.html#ADVISORY-LOCKS)
