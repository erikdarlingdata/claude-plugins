# Save the definition, then drop

Where it sits in the chart: An index > Existing indexes > "How do I drop one safely?" (Save the definition, then drop concurrently)

Postgres can't disable an index. `ALTER INDEX ... DISABLE` is a syntax error, and there's no supported way to keep an index's definition while its data goes away. So the safe way out is to save the exact definition first, with `pg_get_indexdef()`, then drop the index with `DROP INDEX CONCURRENTLY`, which doesn't block reads or writes. If something screams, the saved statement builds it again, concurrently too. An index on a partitioned table is the exception: `DROP INDEX CONCURRENTLY` refuses it with `cannot drop partitioned index ... concurrently`.

## What it costs

A rebuild if you were wrong, and on a big table that isn't instant. It beats reconstructing a definition from memory at 2am, which is why the saved definition goes somewhere permanent, like the migration that drops it.

## What it risks

Indexes that belong to constraints. A primary key or unique constraint's index can't be dropped as an index at all: `cannot drop index ... because constraint ... requires it`. Dropping the constraint fails too when a foreign key depends on it, unless you add `CASCADE`, which drops the foreign key along with it.

This pattern is for plain, non-unique indexes. Before you drop one, search the code for its name, in case something hints it through an extension.

## How fast it works

The write savings start the moment the drop commits. `DROP INDEX CONCURRENTLY` waits for transactions using the table to finish, without blocking the ones that start after it.

## When it backfires

Testing the drop in a transaction on a live server. `BEGIN; DROP INDEX ...; EXPLAIN ...; ROLLBACK;` shows the plan without the index and puts it back, but the DROP takes an exclusive lock on the table until the rollback. In the test, a one-row read of posts waited 1.8 seconds for one. Do that on a copy, or not at all.

## Evidence

Demo code and measurements: [evidence/disable-then-drop.md](../evidence/disable-then-drop.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: DROP INDEX](https://www.postgresql.org/docs/current/sql-dropindex.html)
- [PostgreSQL documentation: System Information Functions (pg_get_indexdef)](https://www.postgresql.org/docs/current/functions-info.html)
