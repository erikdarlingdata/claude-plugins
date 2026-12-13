# Claim it in one statement

Where it sits in the chart: A query > Closes its transactions > It changes data > "Is the table a queue?" (Workers pulling the next job off a table)

Queues in a database kind of suck, but with some care they work fine. The hard part is the claim: many workers asking for the next unclaimed row at the same moment.

Written as a SELECT to find the row and an UPDATE to mark it, two workers find the same row and both process it. Written as one statement with `FOR UPDATE`, every worker lines up behind whichever one holds the next row.

Claim the row with one UPDATE whose subquery picks it with `ORDER BY ... LIMIT 1 FOR UPDATE SKIP LOCKED`, which passes over rows another worker has locked. Index the table so the next row is the first entry in an index of only the rows that are ready.

## What it costs

An index built for the claim: a partial index on the order you hand out work, `WHERE status = 'ready'`, so it only holds the rows that are waiting. Without one, the claim in the test walked the primary key past 90,000 finished jobs and read 181,000 buffers to find the next one, and with it, the claim read 18.

## What it risks

Two traps. Under `REPEATABLE READ` or `SERIALIZABLE`, a claim can land on a row another worker changed after its snapshot, and fails with `could not serialize access due to concurrent update`. That happened 13 to 15 times in 400 claims. Claim at `READ COMMITTED`, or retry.

And a job can get queued twice. A unique index on whatever identifies the job, with `INSERT ... ON CONFLICT DO NOTHING`, drops duplicates quietly. If finished rows stay in the table, it quietly drops a real re-run of the same job too. So either delete rows when they finish, or make the unique key cover something that changes per run, like a scheduled date.

## How fast it works

Immediately. Four workers, 400 jobs, 10 ms of work each: SELECT-then-UPDATE ran 951 jobs to finish 400, with more than 360 of them run twice or more. `FOR UPDATE` ran each job once, one worker at a time, in 4.7 to 5 seconds. `SKIP LOCKED` ran each job once in 1.2 to 1.5 seconds.

## When it backfires

Queues churn rows. Every claim and every finish writes a new row version, and the partial index keeps entries for finished rows until vacuum clears them. After 90,000 jobs finished with autovacuum off, the first claim read 1,082 buffers and the second 266, where a vacuumed table needed 20. Keep autovacuum aggressive on the queue table, and keep [long transactions](long-transactions-keep-dead-rows-around.md) out of the database it lives in.

And claimed rows with nothing to release them. If the claim commits and the work happens after, a worker that dies leaves its row marked as claimed forever. Record when and by whom each row was claimed, and let any worker pick up a row that has sat claimed too long, with a cap on attempts. Doing the work inside the claim's transaction releases the row when a worker dies, but it's one long transaction per job.

## Evidence

Demo code and measurements: [evidence/claim-it-in-one-statement.md](../evidence/claim-it-in-one-statement.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: The Locking Clause (SKIP LOCKED)](https://www.postgresql.org/docs/current/sql-select.html#SQL-FOR-UPDATE-SHARE)
- [PostgreSQL documentation: Partial Indexes](https://www.postgresql.org/docs/current/indexes-partial.html)
