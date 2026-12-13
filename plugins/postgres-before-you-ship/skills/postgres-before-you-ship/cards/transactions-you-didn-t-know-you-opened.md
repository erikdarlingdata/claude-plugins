# Transactions you didn't know you opened

Where it sits in the chart: A query > Closes its transactions > It changes data > "Could a transaction stay open by accident?" (Driver defaults, idle in transaction, errors)

The transaction holding your locks isn't always one you wrote. Postgres itself runs in autocommit, where every statement commits on its own, but drivers can turn that off. Python's database API says a connection starts with autocommit off, so psycopg opens a transaction before the first statement it sends, a SELECT included, and keeps it open until something commits or rolls back.

A session sitting in that state shows up as `idle in transaction`. After a read under `READ COMMITTED`, it holds no row locks and doesn't hold vacuum back, but it still holds a lock on every table it read, so an `ALTER TABLE` waits for it, and every query after the ALTER waits too. After a write, it holds locks on every row it changed and [keeps vacuum from cleaning up](long-transactions-keep-dead-rows-around.md) anything newer, on every table in the database.

Errors leave their own mess. Any error inside a transaction aborts it, and every statement after that fails until the session rolls back.

## What it costs

Deciding where transactions start and end in the application, and saying so in the code: `autocommit=True` on psycopg connections that don't need transactions, and `with conn.transaction():` around the ones that do, so the commit or rollback happens when the block ends.

## What it risks

A forgotten transaction holds its locks until the application commits or the connection closes, which can be never. In the test, a psycopg connection that ran an UPDATE and then sat idle made another session's update of the same row hit a 2-second `lock_timeout`.

An aborted transaction, after an error, had already let go of its locks, and the other session's update went right through. But the connection was useless until it rolled back: every statement failed with `current transaction is aborted, commands ignored until end of transaction block`. A connection pool that doesn't roll back before handing a connection out passes that along to whoever's next.

## How fast it works

These show up fast once you look: `pg_stat_activity` lists every session whose state is `idle in transaction` or `idle in transaction (aborted)`, with when the transaction started, as in the dive.

## When it backfires

Counting on `idle_in_transaction_session_timeout` to clean up. It doesn't just roll back the transaction, it ends the connection. In the test, a session left idle past a 2-second timeout lost its uncommitted UPDATE, and the next statement on that connection failed with `terminating connection due to idle-in-transaction timeout`. The application has to expect that and reconnect, so set the timeout generously and fix the code that needs it.

## Evidence

Demo code and measurements: [evidence/transactions-you-didn-t-know-you-opened.md](../evidence/transactions-you-didn-t-know-you-opened.md). Open it to quote a number or run the demo.

## Reading

- [psycopg documentation: Transactions management](https://www.psycopg.org/psycopg3/docs/basic/transactions.html)
- [PostgreSQL documentation: pg_stat_activity](https://www.postgresql.org/docs/current/monitoring-stats.html#MONITORING-PG-STAT-ACTIVITY-VIEW)
- [PostgreSQL documentation: idle_in_transaction_session_timeout](https://www.postgresql.org/docs/current/runtime-config-client.html#GUC-IDLE-IN-TRANSACTION-SESSION-TIMEOUT)
