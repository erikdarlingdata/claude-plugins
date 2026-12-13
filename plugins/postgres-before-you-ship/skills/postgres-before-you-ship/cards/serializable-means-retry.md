# SERIALIZABLE means retry

Where it sits in the chart: A query > Closes its transactions > It changes data > "Does a rule span more than one row?" (At least one on call, totals that can't go over)

Some rules span rows: at least one doctor stays on call, a budget's line items can't sum past its total. Two transactions can each read the rows, each see the rule holds, each change a different row, and together break it. That's write skew, and neither `READ COMMITTED` nor `REPEATABLE READ` stops it in Postgres, because neither writer touched the other's row.

`SERIALIZABLE` does. Postgres watches what each serializable transaction read, and when two of them couldn't have run one after the other with the same results, it fails one with SQLSTATE `40001` instead of making it wait, and the application has to catch the error and run the whole transaction again.

## What it costs

A retry loop around every serializable transaction, like the one in [Know what you'll do with the error first](know-what-you-ll-do-with-the-error-first.md), and the CPU and memory Postgres spends tracking what each one read. Every transaction that touches the rule has to use it: one `READ COMMITTED` writer on the same rows isn't checked.

## What it risks

Failures that look random. Postgres tracks reads at the level of rows, pages, or whole tables, depending on how much it's tracking, so it can fail transactions that never really conflicted. Under load, expect some steady rate of `40001` and size the retries for it.

## How fast it works

Immediate, once the retry exists. Two sessions each read that both doctors were on call and took themselves off. Under `READ COMMITTED` and `REPEATABLE READ`, both commits succeeded and nobody was left on call. Under `SERIALIZABLE`, the second commit failed with `could not serialize access due to read/write dependencies among transactions`, and one doctor stayed on call.

## When it backfires

Reaching for `SERIALIZABLE` when a lock says it plainer. For a rule over a few known rows, `SELECT ... FOR UPDATE` on those rows makes the second transaction wait and then read the first one's change: in the test, the second session saw one doctor on call and left itself on. No retry, at the price of the wait.

## Evidence

Demo code and measurements: [evidence/serializable-means-retry.md](../evidence/serializable-means-retry.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Serializable Isolation Level](https://www.postgresql.org/docs/current/transaction-iso.html#XACT-SERIALIZABLE)
- [PostgreSQL documentation: Serialization Failure Handling](https://www.postgresql.org/docs/current/mvcc-serialization-failure-handling.html)
