# The app picks your parameter types

Where it sits in the chart: A query > Closes its transactions > It reads data > An existing query > "Is application code sending it?" (ORMs, drivers, parameter types)

Your database driver picks a type for every parameter from the type of the value in your code, and most of the time that's harmless: `varchar` compares as `text`, and any integer type compares to any other integer type with an index. The ones that hurt are numbers that aren't integers. A `numeric` or `double precision` parameter against an `integer` column makes Postgres convert the column on every row, and the index can't be used. In the test below, that turned a 4-buffer index lookup into a parallel scan of 6,370 buffers.

## What it costs

Passing the type the column is. In psycopg that's a Python `int` instead of a `Decimal` or a `float`. In JDBC it's `setInt` or `setLong` instead of `setBigDecimal` or `setDouble`.

## What it risks

Fixing the call you found and missing the others. Every place in the code that queries the column picks its own type. A key mapped as a decimal in one model and an integer in another gets both plans.

## How fast it works

Immediate, once the corrected code is running. There's no shared plan cache to clear.

## When it backfires

Fixing the numbers and not the timestamps. psycopg sends a `datetime` without a time zone as `timestamp`. Against a `timestamptz` column, Postgres reads it in the session's `TimeZone`. The same query returned 359 rows in a session set to UTC and 959 in one set to `America/New_York`, using the index both times.

## Evidence

Demo code and measurements: [evidence/the-app-picks-your-parameter-types.md](../evidence/the-app-picks-your-parameter-types.md). Open it to quote a number or run the demo.

## Reading

- [psycopg 3: Adapting basic Python types](https://www.psycopg.org/psycopg3/docs/basic/adapt.html)
