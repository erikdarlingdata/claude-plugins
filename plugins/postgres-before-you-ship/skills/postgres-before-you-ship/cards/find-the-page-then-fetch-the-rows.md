# Find the page, then fetch the rows

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "Showing results a page at a time?" (OFFSET and LIMIT, ROW_NUMBER, page 1 of 10,000)

A paging query returns one page of results at a time: rows 1 to 100, then 101 to 200, and so on. Write it in two steps:

- Find the keys for one page, using only the narrow columns you sort and filter on.
- Join back to the table for the wide columns, for just those rows.

The first step is only cheap when an index already holds the rows in that order, so every sort order you offer needs one. The index has to hold the key too, because a Postgres index doesn't carry the primary key on its own. Deep pages still read every key before them, and a total count reads every key there is.

## What it costs

An index in the order of each sort you offer, ending with the primary key and keyed for the filters that go with it, and a query written in two steps instead of one.

When users can sort by any column and filter on any combination, no set of indexes covers it. Postgres has no columnstore to fall back on, so that's when to look at a reporting table or a search engine like Elasticsearch.

## What it risks

Sort by something that isn't unique, and rows can show up on two pages, or on none, because ties can come back in a different order each time, so end every sort with the primary key. The [Postgres docs](https://www.postgresql.org/docs/current/queries-limit.html) put it plainly: without an `ORDER BY` that makes the order unique, each `LIMIT` and `OFFSET` gets an unpredictable subset.

A total count with `COUNT(*) OVER ()` reads every matching row to return 100 of them, and a sort on a column no index has in order reads the whole table for every page.

## How fast it works

Page 5,000 of 3.68 million posts took 280,000 buffers and 360 to 430 ms selecting every column straight from `OFFSET`, because every row up to the end of the page got fetched from the table. Finding the keys first took 10,245 buffers and 64 to 74 ms. Seeking from the last row of the previous page read 74 buffers in 0.15 ms at the same depth.

## When it backfires

Someone exports the whole table through the paging screen, 100 rows at a time. Every page reads all the keys before it, so each one is slower than the last.

## Evidence

Demo code and measurements: [evidence/find-the-page-then-fetch-the-rows.md](../evidence/find-the-page-then-fetch-the-rows.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: LIMIT and OFFSET](https://www.postgresql.org/docs/current/queries-limit.html)
- [PostgreSQL documentation: Row Constructor Comparison](https://www.postgresql.org/docs/current/functions-comparisons.html#ROW-WISE-COMPARISON)
