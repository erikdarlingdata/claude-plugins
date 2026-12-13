# Convert the search value, not the column

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "Filtering by date or time zone?" (date_trunc, AT TIME ZONE, or BETWEEN on a timestamp column)

Date filters break the same way other filters do. Wrap the column in a function, and Postgres has to compute it for every row before it can compare anything.

Dates have a few traps of their own. `DATE_TRUNC('day', column) = day` looks like a date comparison, and it reads the whole index. The same question as a range, `column >= day AND column < the next day`, seeks.

`AT TIME ZONE` on the column converts every row in the table. Convert the search values to the column's time zone instead.

And write ranges with `>=` and `<`, not `BETWEEN`, so there's no last moment of the day to get wrong.

## What it costs

Nothing at runtime. Moving the math to the other side takes some care. The end of a range is the start of the next day, month, or year. A time zone conversion happens once, on each search value, converted back to the column's type.

## What it risks

Boundaries. `BETWEEN '2009-02-25' AND '2009-02-25 23:59:59'` looks like the whole day, but `timestamp` keeps fractions of a second, so it missed a post created at 23:59:59.913 and counted 3,305 where the day had 3,306. A range that ends with `<` the next day can't miss anything.

## How fast it works

Immediate. Counting one day of posts out of 3.68 million, `DATE_TRUNC` on the column read the whole index, 11,434 buffers in about 260 ms. The range read 10 buffers in 0.3 ms. Converting the column with `AT TIME ZONE` took 1.2 to 1.4 seconds. Converting the two search values took 0.25 ms.

## When it backfires

Swapping `AT TIME ZONE` for a fixed offset to save time. Converting the search values with `AT TIME ZONE` already costs next to nothing. And adding five hours is wrong for New York every day daylight saving time is in effect. For July 15, 2009, it missed 117 posts from the first hour of the day and counted 118 from July 16.

## Evidence

Demo code and measurements: [evidence/convert-the-search-value-not-the-column.md](../evidence/convert-the-search-value-not-the-column.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: AT TIME ZONE](https://www.postgresql.org/docs/current/functions-datetime.html#FUNCTIONS-DATETIME-ZONECONVERT)
- [Learn T-SQL With Erik: AT TIME ZONE Performance](https://erikdarling.com/learn-t-sql-with-erik-at-time-zone-performance/)
