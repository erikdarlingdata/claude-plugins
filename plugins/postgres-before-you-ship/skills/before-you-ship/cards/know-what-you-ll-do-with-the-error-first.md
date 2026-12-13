# Know what you'll do with the error first

Where it sits in the chart: A query > Closes its transactions > It changes data > "What happens when it fails?" (Decide before you write an EXCEPTION block)

Before writing any error handling, decide what you want to happen. As far as I'm concerned there are four outcomes:

- Print an informational message and keep chugging along.
- Raise and log the error and stop everything, with or without a rollback.
- Raise and log it and keep going.
- Use the type of error to retry the thing you were trying to do.

If you're not going to do one of those, there's no point in error handling in your functions. Transactions are a different story: in Postgres, any error inside a transaction aborts it, so you get all-or-nothing without writing anything, as long as something rolls back afterward.

## What it costs

Thinking time before coding time. And some checks don't belong in the database at all. If an application sends a start date that's after the end date, catch it in the application before the query ever arrives. The application server is a lot cheaper than the database server.

Inside the database, a PL/pgSQL `EXCEPTION` clause costs something every time its block starts, because each entry opens a subtransaction, failing or not. A loop that entered one 200,000 times took 97 to 103 ms against 32 to 35 ms without it, with nothing failing. Catching costs more: 200,000 calls to a function that divided by zero and caught it took 0.7 to 0.8 seconds, against 90 ms for one that checked with `CASE`. Check for the errors you can predict instead of catching them.

And when the block writes, each entry takes a subtransaction ID. Past 64 in one transaction, the session's cache of them overflows, and every other session's visibility checks get more expensive.

## What it risks

Retrying the wrong errors. Serialization failures (SQLSTATE `40001`), deadlocks (`40P01`), and lock timeouts (`55P03`) are worth another try. Most other errors will fail the same way twice, so let them through.

## How fast it works

Brief conflicts usually clear within a retry or two. Back off exponentially with a little random jitter, so two sessions that collided once don't collide again on the same schedule. In the test, a row held for one second took three retries and 1.3 to 1.4 seconds.

## When it backfires

Retrying without rolling back. After the first failure, the transaction is aborted, and the retry inside it failed at once with `current transaction is aborted, commands ignored until end of transaction block` (SQLSTATE `25P02`), even though the lock it had waited on was gone. Roll back, then retry the whole transaction, which is why the retry loop belongs in the application: a serialization failure needs a new transaction, and a function can't start one.

## Evidence

Demo code and measurements: [evidence/know-what-you-ll-do-with-the-error-first.md](../evidence/know-what-you-ll-do-with-the-error-first.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Trapping Errors in PL/pgSQL](https://www.postgresql.org/docs/current/plpgsql-control-structures.html#PLPGSQL-ERROR-TRAPPING)
- [PostgreSQL documentation: Error Codes](https://www.postgresql.org/docs/current/errcodes-appendix.html)
- [PostgreSQL documentation: Serialization Failure Handling](https://www.postgresql.org/docs/current/mvcc-serialization-failure-handling.html)
- [The Art Of The SQL Server Stored Procedure: Error Handling](https://erikdarling.com/the-art-of-the-sql-server-stored-procedure-error-handling/)
