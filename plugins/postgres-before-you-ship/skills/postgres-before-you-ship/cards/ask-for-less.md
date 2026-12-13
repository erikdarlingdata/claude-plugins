# Ask for less

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "How much data are you asking for?" (SELECT *, wide rows)

`SELECT *` is a bad habit, and I say that as someone who types it in demos and apologizes for it.

Every column you drag along makes the query harder to cover with an index. A [covering index](https://www.postgresql.org/docs/current/indexes-index-only-scans.html) holds every column the query needs, so Postgres can answer from the index alone with an index-only scan. A Postgres index holds only the columns you put in it, not the primary key, so even `id` has to be there. Ask for one column it doesn't have, and every row means a trip to the table.

Width also costs after the read. Each sort gets `work_mem`, 4 MB by default, and each hash twice that, and rows that don't fit go to disk. Row width is a tax on everything downstream of the read.

## What it costs

On a new query, typing out the columns you need, and nothing at runtime.

## What it risks

On a query that already runs, removing columns is a contract change: something downstream might read them. Check who else depends on the query before you trim.

## How fast it works

The next execution. Postgres doesn't reserve memory up front, so nothing waits for a grant, but each sort gets `work_mem`. In the demo below, three columns sorted in 1.8 MB of memory and `SELECT *` spilled 18 MB to disk.

## When it backfires

When your queries can't use the index-only scans they could, and their sorts end up on disk.

## Evidence

Demo code and measurements: [evidence/ask-for-less.md](../evidence/ask-for-less.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Index-Only Scans and Covering Indexes](https://www.postgresql.org/docs/current/indexes-index-only-scans.html)
- [PostgreSQL documentation: TOAST](https://www.postgresql.org/docs/current/storage-toast.html)
