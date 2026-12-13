# Locks last as long as the transaction

Where it sits in the chart: A query > Closes its transactions > It changes data > "How long are you holding locks?" (Every lock lasts until the transaction ends)

Modifications lock the rows they change, and those locks stay put until the transaction commits or rolls back, not until the statement finishes. A transaction that updates one table and then runs a slow query against another is still blocking everyone who wants to change those rows. Readers don't wait on row locks in Postgres, so this is writers waiting on writers.

Nothing decides when a wait is long enough, either. `lock_timeout`, `statement_timeout`, and `transaction_timeout` (**Postgres 17** and later) are all off by default, and `deadlock_timeout` only says how long to wait before checking for a deadlock. Unless someone set one of the first three, the application's timeout is the only thing that ends the wait.

## What it costs

Keeping transactions short takes some design work. Do the slow reads, the calculations, and the calls out to anything else before `BEGIN`, not inside it.

## What it risks

Locks you didn't write. `SELECT ... FOR UPDATE` locks rows the way a DELETE does, which is stronger than most UPDATEs: it blocks the foreign key checks from child inserts, where `FOR NO KEY UPDATE` doesn't. A foreign key locks too: inserting a child row takes a `FOR KEY SHARE` lock on its parent, so while that insert's transaction was open, deleting the parent or changing its key waited, though updating the parent's name didn't.

What you don't have to worry about is escalation. Row locks live in the rows themselves, so updating 20,451 users added nine entries to `pg_locks`, all for tables, indexes, and the transaction itself.

## How fast it works

Immediate. Locks release at `COMMIT`, so every second you cut from a transaction comes off every wait queued behind it.

## When it backfires

Splitting work into short transactions that each leave the data half-done. Short is good, but short and inconsistent is a bug. Keep work that must succeed or fail together in one transaction, and make that transaction fast.

## Evidence

Demo code and measurements: [evidence/locks-last-as-long-as-the-transaction.md](../evidence/locks-last-as-long-as-the-transaction.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Explicit Locking](https://www.postgresql.org/docs/current/explicit-locking.html)
- [PostgreSQL documentation: lock_timeout](https://www.postgresql.org/docs/current/runtime-config-client.html#GUC-LOCK-TIMEOUT)
- [Learn T-SQL With Erik: Transactions and Blocking and Confusion](https://erikdarling.com/learn-t-sql-with-erik-transactions-and-blocking-and-confusion/)
