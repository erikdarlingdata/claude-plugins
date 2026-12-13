# Pass lists as arrays

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "Passing in a list of values?" (Comma-separated strings, arrays, temp tables)

Apps send lists as comma-separated strings. In Postgres, turn the string into an [array](https://www.postgresql.org/docs/current/arrays.html) of the column's type, then filter with `= ANY` or unnest it into a join. Postgres sees the values in an array it can evaluate while planning, so the estimate follows the list: 20,847 rows estimated for 13,285 here, from one busy user and 99 quiet ones.

Most drivers can also send an array parameter directly, with no string at all. A prepared statement plans its first five runs with the values in it. The generic plan after that guessed low, 1,109 rows, and still chose an index scan.

A temp table is the other way to hold a list, and it has a catch. Autovacuum never analyzes temp tables, so until you run `ANALYZE` on one, the planner guesses: 2,550 rows for 100 here, and a plan that scanned all 3.68 million posts.

## What it costs

Casting the split string to an array of the column's type, once. If the list goes into a temp table instead, an `ANALYZE` after loading it.

## What it risks

Values that don't convert. The cast fails the whole query on a stray letter, and on an empty value: a trailing comma or two commas in a row leave an empty string, and an empty string isn't an integer. `STRING_TO_ARRAY(list, ',', '')` turns empty values into NULLs, which `= ANY` never matches.

## How fast it works

The next query. Both array forms took 95 to 160 ms for 100 users, 13,285 posts and 24,567 comments. The same list in a temp table nobody had analyzed took 1.9 to 2 seconds, and 87 ms after `ANALYZE`.

## When it backfires

Reaching for a temp table out of habit. It's the form that needs the extra step, and every one you create writes rows into the system catalogs that turn into dead rows when it's dropped.

## Evidence

Demo code and measurements: [evidence/pass-lists-as-arrays.md](../evidence/pass-lists-as-arrays.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Arrays](https://www.postgresql.org/docs/current/arrays.html)
- [PostgreSQL documentation: string_to_array](https://www.postgresql.org/docs/current/functions-array.html)
