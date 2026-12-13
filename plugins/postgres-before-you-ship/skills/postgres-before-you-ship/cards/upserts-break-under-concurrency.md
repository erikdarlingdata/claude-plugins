# Upserts break under concurrency

Where it sits in the chart: A query > Closes its transactions > It changes data > "Is it an upsert?" (Update it if it's there, insert it if it isn't)

An upsert updates the row if it's there and inserts it if it isn't. Run single-threaded, every way of writing that works. Run concurrently, most of them fail, because two sessions can both look, both see no row, and both insert.

Postgres has a statement built for this: `INSERT ... ON CONFLICT`. It inserts, and if a unique index says the row is already there, it updates that row or does nothing instead, without the race. Checking first, updating first, and `MERGE` all lost the race in testing, so being one statement doesn't save `MERGE`.

## What it costs

A unique index or constraint on the columns that decide whether the row exists. `ON CONFLICT` with a target uses it to find the conflict, so it won't run without one: `there is no unique or exclusion constraint matching the ON CONFLICT specification`. A bare `ON CONFLICT DO NOTHING` does run without one, and then nothing stops the duplicate.

## What it risks

Get-or-create. `ON CONFLICT DO NOTHING ... RETURNING id` returns nothing when the row was already there, so the code that needed the id has to go look for it, and the race is back. **Postgres 19** adds `ON CONFLICT DO SELECT`, which returns the existing row. On **18** and earlier, a `DO UPDATE` that sets a column to itself returns it too, at the price of writing a new version of the row every time.

And `SERIALIZABLE` isn't a shortcut. Checking first at `SERIALIZABLE` traded the unique violations for about as many serialization failures, which the application has to retry.

Neither is `ON CONFLICT` itself above `READ COMMITTED`. At `REPEATABLE READ`, the same race failed 1,230 to 1,330 of 2,000 calls with `could not serialize access due to concurrent update`.

## How fast it works

Immediately: the violations stop when the `ON CONFLICT` version deploys. Four sessions racing to upsert the same 500 new keys got 1,410 to 1,460 unique violations out of 2,000 calls by checking first or updating first, 1,210 to 1,250 with `MERGE`, and none with `ON CONFLICT`.

## When it backfires

Identity gaps. Every insert attempt takes the next identity value before it finds out about the conflict, and the value isn't given back. After one row and 1,002 upserts that all hit it, the next new row got id 1004. That's fine for a surrogate key and a surprise for anyone who reads the ids as a count.

And duplicates in the same statement. `ON CONFLICT DO UPDATE` can't update one row twice, so a batch with the same key in it twice fails with `ON CONFLICT DO UPDATE command cannot affect row a second time`, and the duplicates have to come out of the source first.

## Evidence

Demo code and measurements: [evidence/upserts-break-under-concurrency.md](../evidence/upserts-break-under-concurrency.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: INSERT ... ON CONFLICT](https://www.postgresql.org/docs/current/sql-insert.html#SQL-ON-CONFLICT)
- [PostgreSQL documentation: Transaction Isolation (serialization failures)](https://www.postgresql.org/docs/current/transaction-iso.html)
