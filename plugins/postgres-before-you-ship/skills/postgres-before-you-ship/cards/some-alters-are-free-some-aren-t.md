# Some ALTERs are free. Some aren't.

Where it sits in the chart: A table > An existing table > "Adding a column" (Catalog-only, or a rewrite?)

Adding a column is either a catalog-only change, done in milliseconds regardless of table size, or a rewrite of every row under an `ACCESS EXCLUSIVE` lock, which blocks every other query on the table, reads included.

The rules in Postgres are short. A nullable column with no default is catalog-only. So is a default Postgres can work out once, like a literal or `NOW()`: it's stored once and handed to every existing row. A default that's different per row, like `RANDOM()` or `gen_random_uuid()`, rewrites the table, and so do a `STORED` generated column, an identity column, and a column whose type is a domain with a constraint. A `VIRTUAL` generated column (**Postgres 18** and later) is computed when read, so adding one is catalog-only. Test the exact ALTER on a production-sized copy anyway.

And the ALTER isn't the only question. Look at how wide the table already is before making it wider, and think about how queries will use the column. That belongs to the index door, starting with [Widen before you add](widen-before-you-add.md).

## What it costs

Catalog-only: nearly free. A rewrite: time, WAL, and twice the table's space while the new copy is built, all under a lock that blocks everyone.

## What it risks

Trusting the ten-row dev table, where everything finishes instantly. And `NOT NULL` with no default fails outright on a table with rows in it: `column ... contains null values`.

## How fast it works

On a million rows, the nullable column, `NOT NULL DEFAULT 0`, and `DEFAULT NOW()` each took about 1 ms, and so did a `VIRTUAL` generated column. `DEFAULT RANDOM()` took 1.3 to 1.4 seconds and a `STORED` generated column 1.6 to 2.4, and both gave the table a new file.

## When it backfires

The lock queue. Even a catalog-only ALTER needs `ACCESS EXCLUSIVE` for a moment, so it waits behind every running query and open transaction on the table, and every new query waits behind it. In the test, a 1 ms `ADD COLUMN` waited 3.5 seconds behind a transaction that had read the table, and a one-row SELECT that arrived after it waited 3 seconds. Give the ALTER a short `lock_timeout` so it gives up instead of holding the line, and retry.

And any view created with `SELECT *` keeps the columns it had when it was created. It won't show the new column until someone recreates it.

## Evidence

Demo code and measurements: [evidence/some-alters-are-free-some-aren-t.md](../evidence/some-alters-are-free-some-aren-t.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: ALTER TABLE (Notes)](https://www.postgresql.org/docs/current/sql-altertable.html#SQL-ALTERTABLE-NOTES)
- [PostgreSQL documentation: Generated Columns](https://www.postgresql.org/docs/current/ddl-generated-columns.html)
- [PostgreSQL documentation: lock_timeout](https://www.postgresql.org/docs/current/runtime-config-client.html#GUC-LOCK-TIMEOUT)
