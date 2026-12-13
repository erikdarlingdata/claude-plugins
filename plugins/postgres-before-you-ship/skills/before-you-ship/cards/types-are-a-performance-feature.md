# Types are a performance feature

Where it sits in the chart: A table > A new table > "What types are these columns, really?" (Numbers as text, numeric everywhere, dates as strings)

Every mismatched or oversized type is a promise you'll pay for later. Postgres doesn't have SQL Server's MAX-type problems, since `text` and `varchar(n)` are stored the same way, but it still pays for numbers and keys stored as the wrong thing.

Text compares through the database's collation, its rules for sorting and comparing strings, and that's much slower than comparing integers. `numeric` is exact decimal math done in software. Ids stored as text sort as text, so 100 comes before 9, and dates stored as text sort correctly only while every row uses the same year-first format, which nothing enforces. Comparing a column to a value of another type is its own trap, covered in [How you filter](filter-so-indexes-can-help-you.md) and [The app picks your parameter types](the-app-picks-your-parameter-types.md).

## What it costs

Some thought at `CREATE TABLE`, and a conversation with whoever owns the data access code about which parameter types it sends.

## What it risks

Types are the hardest thing to change on a live table, so the wrong choice compounds. [The most dangerous ALTER](the-most-dangerous-alter.md) shows how bad that change gets.

## How fast it works

From the first query that touches the column. Counting the distinct owners of 3.57 million posts, with no index to help, took:

- 0.63 to 1 second as `integer`
- 1.8 to 2 seconds as `numeric`
- 5.2 to 6.2 seconds as `text`

A random UUID per row took 1.2 to 1.6 seconds as `uuid` and 8.7 to 10 seconds stored as text. Its index was 107 MB as `uuid` and 201 MB as text.

## When it backfires

Going too narrow. A type that fits today's data but not next year's turns into the most dangerous ALTER on your busiest table. An `integer` identity stops at 2,147,483,647, and anything that multiplies two integers can hit `integer out of range` long before that, which the test data for the batching card did on its first try.

## Evidence

Demo code and measurements: [evidence/types-are-a-performance-feature.md](../evidence/types-are-a-performance-feature.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Numeric Types](https://www.postgresql.org/docs/current/datatype-numeric.html)
- [PostgreSQL documentation: Collation Support](https://www.postgresql.org/docs/current/collation.html)
- [PostgreSQL documentation: UUID Type](https://www.postgresql.org/docs/current/datatype-uuid.html)
