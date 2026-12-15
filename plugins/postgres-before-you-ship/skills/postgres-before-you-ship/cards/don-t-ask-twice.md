# Don't ask twice

Where it sits in the chart: A query > Closes its transactions > It changes data > "Do you need the rows you just changed?" (New identity values, archiving, before-and-after)

When code needs to know what a modification did, the usual move is a second query. That's `SELECT MAX(id)` afterward to find the row you just inserted, or a SELECT beforehand to save what a DELETE is about to remove. That second query is a race. Other sessions can change the table in between, and `SELECT MAX(id)` will happily hand you someone else's row.

`RETURNING` hands back the rows a modification touched as part of the modification itself, on INSERT, UPDATE, DELETE, and MERGE. You get every generated identity value and every deleted row, and on **Postgres 18** and later, `old` and `new` give you the before and after of every update. Put the modification in a CTE, and the rest of the statement can use those rows directly: move rows to an archive, or insert a user and their first post, in one statement.

## What it costs

Next to nothing for a handful of rows. For big modifications, every returned row goes to the client unless a CTE hands it to another statement on the server instead.

## What it risks

Statements in one `WITH` all see the same snapshot. A CTE that updated order 3 to `paid` returned it, while the SELECT in the same statement still read `new`. Use the CTE's `RETURNING` rows, not the table, for anything that depends on the change.

And the rows come back in no guaranteed order, so don't match them to your input by position. To tie new identity values back to source rows, use the [MERGE trick](what-merge-does-better.md).

## How fast it works

Immediately: one statement instead of two, and no gap for another session to slip into.

## When it backfires

`LASTVAL()` once someone adds a trigger. It returns the last sequence value the session took from any sequence, and a trigger's insert counts. In the test, `LASTVAL()` returned the order's id, 6, until an audit trigger went on the table, and after that it returned the audit row's id, 1000, in code nobody changed, while `RETURNING` kept returning the order's id.

`CURRVAL()` names its sequence, so an audit trigger doesn't change its answer. It's still a second trip for a value `RETURNING` already hands back.

On its own, `RETURNING` is a poor audit trail, too: it only records changes made by the statements you remembered to add it to.

## Evidence

Demo code and measurements: [evidence/don-t-ask-twice.md](../evidence/don-t-ask-twice.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Returning Data from Modified Rows](https://www.postgresql.org/docs/current/dml-returning.html)
- [PostgreSQL documentation: Data-Modifying Statements in WITH](https://www.postgresql.org/docs/current/queries-with.html#QUERIES-WITH-MODIFYING)
