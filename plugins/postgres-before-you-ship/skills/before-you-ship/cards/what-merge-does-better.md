# What MERGE does better

Where it sits in the chart: A query > Closes its transactions > It changes data > Is it a MERGE? > I'm sure > "Why MERGE at all?" (Two things it does that other statements don't)

`MERGE` has been in Postgres since **Postgres 15**. It's its own implementation, so SQL Server's list of MERGE bugs doesn't carry over, but it isn't an upsert, and the next card has the catches. What it does that the other statements don't:

- If a target row matches more than one source row and both reach an action, `MERGE` throws an error instead of quietly picking one. An `UPDATE ... FROM` with the same duplicates finishes anyway, with whichever source row it met first.
- Its `RETURNING` clause (**Postgres 17** and later) can return source columns next to the target's, plus `merge_action()` to say what it did to each row. A plain INSERT's `RETURNING` can only see the table it inserted into.

## What it costs

Writing it correctly: a source that's unique on the join key, an `ON` clause that matches only what you mean to match, and no reliance on it for concurrent upserts.

## What it risks

Everything on the next card still applies. The upsides don't cancel the catches. They're reasons to take them on knowingly.

## How fast it works

Immediately. Duplicate source rows failed the `MERGE` with `MERGE command cannot affect row a second time` the first time they showed up, while the equivalent UPDATE finished, and was wrong.

## When it backfires

You were warned at the door.

## Evidence

Demo code and measurements: [evidence/what-merge-does-better.md](../evidence/what-merge-does-better.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: MERGE](https://www.postgresql.org/docs/current/sql-merge.html)
