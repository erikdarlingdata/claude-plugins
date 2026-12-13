# Think in batches

Where it sits in the chart: A query > Closes its transactions > It changes data > "Are you doing this row by row?" (Loops, one INSERT per row, calling a function per row)

Postgres is built to touch millions of rows in one statement. A loop that runs a statement per row pays executor startup every time, and parsing and planning too unless the statement is prepared, plus a commit and a WAL flush (a write to the write-ahead log on disk) for every row when each one commits on its own. From an application, add a round trip per row. It also hides the real work from the planner, so it never gets to plan the job as a whole.

There's no lock escalation in Postgres, so the case for batches is different from SQL Server's. One big UPDATE holds a lock on every row it changed until it commits, and it's one long transaction for [vacuum to wait on](long-transactions-keep-dead-rows-around.md). The middle ground is a loop over batches of a few thousand rows, each committed on its own, walking the primary key.

Loading rows from an application works the same way. One INSERT per row is the slow end, and `COPY` is the fast one.

## What it costs

Rewriting a loop as a set-based statement costs developer time and testing, and nothing at runtime. A batch loop adds a little code: a procedure with a key to walk and a `COMMIT` per batch, which has to be a procedure, because functions can't commit.

## What it risks

One giant statement means one giant transaction. In the test, a single UPDATE of 963,359 rows held them all locked until it committed, so another session's one-row update in that range waited about 2 seconds. A session updating a row outside the range didn't wait at all.

Batching doesn't make the work smaller. Both ways wrote about 470 MB of WAL and grew the table from 300 MB to 445 MB, because every updated row gets a new version either way. What batches buy is short transactions, so locks clear, vacuum can keep up between them, and replicas get the WAL in steady pieces.

## How fast it works

Orders of magnitude, against row by row. Updating 963,359 rows one at a time, committing each, took 73 to 82 seconds, even inside the server. One UPDATE took 4.3 to 4.7 seconds, and batches of 1,000 to 5,000 took 5.4 to 6.2.

Loading 20,000 rows from Python with psycopg took 2.7 to 3.7 seconds as one autocommitted INSERT per row, 1.6 to 2.1 seconds in one transaction, 200 to 260 ms with `executemany`, 120 to 160 ms as one INSERT from arrays, and 38 to 46 ms with `COPY`.

## When it backfires

Calling the batch procedure inside a transaction. A `COMMIT` in a procedure only works when the `CALL` is the outermost statement, so `BEGIN; CALL ...;` fails at the first batch with `invalid transaction termination`. psycopg opens a transaction before the first statement unless the connection is in autocommit mode, so the same `CALL` from Python failed the same way.

And each batch commits on its own, so a failure halfway through leaves half the rows changed. Plan for restarting from the last key, or for putting the old values back.

## Evidence

Demo code and measurements: [evidence/think-in-batches.md](../evidence/think-in-batches.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Populating a Database](https://www.postgresql.org/docs/current/populate.html)
- [PostgreSQL documentation: Transaction Management in procedures](https://www.postgresql.org/docs/current/plpgsql-transactions.html)
- [psycopg documentation: Using COPY TO and COPY FROM](https://www.psycopg.org/psycopg3/docs/basic/copy.html)
- [All About SQL Server Stored Procedures: Batching Modifications](https://erikdarling.com/all-about-sql-server-stored-procedures-batching-modifications/)
