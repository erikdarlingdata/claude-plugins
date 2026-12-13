# Long transactions keep dead rows around

Where it sits in the chart: A query > Closes its transactions > It reads data > An existing query > "Is a long transaction holding up cleanup?" (MVCC, dead rows, and idle in transaction)

In Postgres, readers don't wait on writers. An UPDATE writes a new version of the row and leaves the old one where it was, so a query that started before the change keeps reading the old version, and one that starts after reads the newest committed one. Two writers changing the same row still take turns.

The price is the old versions. Once no transaction can need them anymore, vacuum removes them. Until then they're dead rows, and every scan of the table reads past them. One transaction left open in the wrong way, on any table in the database, keeps vacuum from removing anything newer than its snapshot.

## What it costs

Dead rows and the vacuuming that clears them. Every UPDATE leaves the old row behind, and so does every DELETE. Updating half of a 100,000-row table left 50,000 dead rows for the next vacuum. Autovacuum handles that on its own, as long as nothing holds it back.

## What it risks

Code that reads, then writes what it read. Readers don't wait, so a SELECT can read a balance another transaction is about to change. In the test, one session read 100.00 and set the balance to 105.00, while another session subtracted 10 in between. The final balance was 105.00, and the 10 was gone. Do the arithmetic in the UPDATE (`SET balance = balance - 10`), or read with `SELECT ... FOR UPDATE` so the second writer waits.

## How fast it works

Nothing to turn on, because Postgres always works this way. In the test, a plain read returned the committed balance in 1 ms while another session's uncommitted UPDATE held the row, and a second UPDATE of the same row waited 3 seconds for it.

## When it backfires

Transactions that hold a snapshot open. A `REPEATABLE READ` or `SERIALIZABLE` transaction holds one from its first query until it ends. A `READ COMMITTED` transaction holds one while a statement runs, and once it has written anything, its transaction ID holds the line until it ends. In the test, a `REPEATABLE READ` transaction that read one row of the badges and then sat idle kept vacuum from removing any of 50,000 dead rows in an unrelated table. A `READ COMMITTED` transaction that only read didn't, and one that updated a badge did.

Standbys with `hot_standby_feedback` on, and the physical replication slots they use, can hold the same line from outside the database, and so can a forgotten prepared transaction in `pg_prepared_xacts`. A logical slot only holds back dead rows in the system catalogs.

## Evidence

Demo code and measurements: [evidence/long-transactions-keep-dead-rows-around.md](../evidence/long-transactions-keep-dead-rows-around.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Concurrency Control (MVCC)](https://www.postgresql.org/docs/current/mvcc-intro.html)
- [PostgreSQL documentation: Routine Vacuuming](https://www.postgresql.org/docs/current/routine-vacuuming.html)
- [PostgreSQL documentation: idle_in_transaction_session_timeout](https://www.postgresql.org/docs/current/runtime-config-client.html#GUC-IDLE-IN-TRANSACTION-SESSION-TIMEOUT)
