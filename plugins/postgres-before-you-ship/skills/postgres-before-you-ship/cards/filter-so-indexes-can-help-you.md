# Filter so indexes can help you

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "How are you filtering?" (Functions on columns, mismatched types, wildcards)

You'll hear that some queries "can't use indexes" because of how they're written, or more precisely, that they can't use them efficiently.

B-tree indexes put data in order, and wrapping a column in a function or doing math on it prevents a seek into that order. The same goes for comparing it to a type that forces the column to convert, and for a `LIKE` that leads with a wildcard. Postgres doesn't rewrite any of them for you, not even a cast from `timestamp` to `date`. And with the database's default collation, even `LIKE 'Jon%'` can't seek a plain B-tree index on a text column. `ILIKE` is worse: a B-tree can't help it at all, unless the pattern starts with characters that have no upper or lower case.

The jargon for a predicate (a filter condition) that an index can seek with is SARGable. A Postgres plan doesn't say seek. Look for an index scan with the predicate under `Index Cond`. Hiding the expression inside a CTE or a subquery doesn't help either. When you're stuck, an index on the expression itself is the escape hatch.

## What it costs

Nothing to buy. Write the predicate against the bare column. Use `IS NULL` instead of `COALESCE(col, sentinel) = sentinel`, a date range instead of `EXTRACT(YEAR FROM col)`, and parameter types that match the column's type.

## What it risks

Rewrites can change results if you're careless. `COALESCE(location, '') = ''` matches the NULLs and the empty strings: 182,746 users. So the SARGable equivalent is `location = '' OR location IS NULL`, not `IS NULL` alone, which found 167,796.

## How fast it works

Immediate, and biggest when the query only needs a small number of rows. If it has to read most of the table anyway, no seek will save it.

## When it backfires

Stop reading and start fixing your query.

## Evidence

Demo code and measurements: [evidence/filter-so-indexes-can-help-you.md](../evidence/filter-so-indexes-can-help-you.md). Open it to quote a number or run the demo.

## Reading

- [SARGability Week: What Is It, Anyway?](https://erikdarling.com/sargability-week-what-is-it-anyway/)
- [PostgreSQL documentation: Operator Classes and Operator Families](https://www.postgresql.org/docs/current/indexes-opclass.html)
