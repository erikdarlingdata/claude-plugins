# Index the expression itself

Where it sits in the chart: An index > A new index > "Filtering on an expression you can't rewrite?" (Math across two columns, LOWER(), function results)

Some filters can't be rewritten to use an index on a plain column. `closed - opened > CAST('1 day' AS interval)` compares two columns from the same row, so there's no search value to move the math onto, and `LOWER(displayname) = 'jon skeet'` has to lowercase every name to check it.

Postgres can index the expression directly, with no computed column needed: `CREATE INDEX ... ON users (LOWER(displayname))` stores the lowercased names in order, and a query that uses the same expression uses the index. After `ANALYZE`, Postgres keeps statistics on the expression too, so its estimates improve along with the lookup.

## What it costs

An index to build and maintain like any other: every insert, and every update to a column in the expression, recalculates it. Every function in the expression has to be `IMMUTABLE`, so `NOW()` is out: `functions in index expression must be marked IMMUTABLE`.

## What it risks

Expression matching is literal-minded. The `LOWER(displayname)` index served `LOWER(displayname) = 'jon skeet'`, and nothing else: `UPPER()`, `ILIKE`, and `LIKE 'jon sk%'` on the lowered name all went back to scanning. The prefix search needs the index built with `text_pattern_ops`, the way [How you filter](filter-so-indexes-can-help-you.md) shows.

The duration index matched `closed - opened > ...` and not `opened + CAST('1 day' AS interval) < closed`, which asks the same question.

## How fast it works

Immediate, for the queries that match. Finding Jon Skeet by lowercased name read 5,400 to 6,500 buffers in 110 to 120 ms without the index, and 4 buffers in under 0.1 ms with it. Counting the 2,000 tickets open more than a day went from 73 to 83 ms to 7 to 10 ms.

## When it backfires

Reaching for a generated column to do it the SQL Server way. A `VIRTUAL` generated column, the default kind on **Postgres 18** and later, can't be indexed: `indexes on virtual generated columns are not supported`. A `STORED` one can, but adding it rewrites the table, as [Some ALTERs are free](some-alters-are-free-some-aren-t.md) showed, so index the expression and skip the column.

## Evidence

Demo code and measurements: [evidence/index-the-expression-with-a-computed-column.md](../evidence/index-the-expression-with-a-computed-column.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Indexes on Expressions](https://www.postgresql.org/docs/current/indexes-expressional.html)
- [PostgreSQL documentation: Generated Columns](https://www.postgresql.org/docs/current/ddl-generated-columns.html)
