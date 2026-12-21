---
name: postgres-before-you-ship
description: Trade-offs to check before shipping Postgres code, from Erik Darling's "Before you ship that" chart. Use when someone is writing or changing a SQL query or PL/pgSQL function for PostgreSQL, designing or altering a table, adding an index or cleaning up existing ones, or asks for a review of code or a pull request that touches Postgres. Each card gives one action and what it costs, what it risks, how fast it works, and when it backfires.
---

# Before you ship that

This is the agent version of the Postgres chart at https://erikdarling.com/before-you-ship/postgres/. The chart walks a developer through questions about the code they're working on, and each question leads to a card with one action and its trade-offs. The cards are in `cards/`, and each card's demo code and measurements are in `evidence/`, both next to this file.

For T-SQL that is moving from SQL Server, start with the [sqlserver-to-postgres](../sqlserver-to-postgres/SKILL.md) skill next to this one. It points each T-SQL pattern at one of these cards.

## How to use it

1. If you have code to review (a diff, a script, a function), start with [Start from the code](#start-from-the-code) and note every card it points to. If you're helping someone design something, start with [the map](#the-map): work out whether it's a query (reads or changes data, new or already running), a table (new or already in use), or an index (new, or the ones already there), and go through that path's questions.
2. Skip what doesn't fit the code in front of you.
3. Read each card that fits before saying anything about it. The title alone isn't enough. The card has the action and its trade-offs. Open its evidence file only to quote a number or run the demo.
4. If a card needs a plan, `pg_stat_statements` numbers, index usage stats or a production-sized test, ask the author for exactly that and mark the finding unverified. Do not infer it from the diff.
5. Report in the format under [Reporting](#reporting). The numbers on the cards are what the tests showed, not what the user's server will do.
6. If nothing here covers the problem, say so. Don't stretch a card to fit.

## About the cards

- Versions are in bold where they matter: **Postgres 19**, **Postgres 18** and later, and so on. Check the user's version before passing on advice that depends on one.
- The demos build their own tables, and most end with a line that drops them. Run one card's demo at a time in a scratch database. Cards that need the [Stack Overflow 2010 database](https://smartpostgres.com/posts/announcing-early-access-to-the-stack-overflow-sample-database-download-for-postgres/) say so.
- Tested on PostgreSQL 19.0 and 18.7 with default settings, unless a card says otherwise.
- Timings are from a two-core VM. Compare them to each other, not to the user's server.

## First: an open transaction

Look for code that can leave a transaction open before anything else: a `BEGIN` with a path that never reaches `COMMIT` or `ROLLBACK`, a driver with autocommit off and no commit on some path, an error handler that swallows the error and carries on. Report every one first, above every other finding.

What to tell the author:

A transaction left open keeps its locks until it ends. If it has written anything, or it runs at `REPEATABLE READ` or `SERIALIZABLE`, it also holds back vacuum on every table in the database. Postgres can't remove dead rows that the open transaction might still need.

In a test, a session left idle in transaction after one `INSERT` into a different table kept `VACUUM` from removing any of 50,000 deleted rows until it committed. The same session at `READ COMMITTED` after only a read held nothing back. A long-running statement holds back vacuum the same way, at any isolation level.

The usual source is the driver. psycopg starts a transaction with the first statement unless autocommit is on, and waits for a commit that some code path never sends.

Find them in `pg_stat_activity`, where `state` is `idle in transaction`, and set `idle_in_transaction_session_timeout` so they can't sit there forever.

The cards that go deeper: [Transactions you didn't know you opened](cards/transactions-you-didn-t-know-you-opened.md) and [Long transactions keep dead rows around](cards/long-transactions-keep-dead-rows-around.md).

## Start from the code

Scan the code for these and read the cards they point to. One statement can match several rows. The map covers what the code can't show, like how a query runs today and who depends on it.

### Queries that read

- `SELECT *`, or more columns than the caller uses → [Ask for less](cards/ask-for-less.md)
- `work_mem` raised for the whole server, a plan with `Sort Method: external merge  Disk:` or a Hash node with more than one batch, `temporary file` lines in the log → [Raise work_mem for one role](cards/raise-work-mem-for-one-role.md)
- `OFFSET ... LIMIT` deep into a result, `ROW_NUMBER()` paging, `COUNT(*) OVER ()` next to a page of rows → [Find the page, then fetch the rows](cards/find-the-page-then-fetch-the-rows.md)
- A function or cast on a column in `WHERE` or `ON` (`LOWER(col)`, `COALESCE(col, ...)`, `CAST(col AS ...)`), `LIKE '%...'` or `ILIKE`, a column compared to a value of another type → [Filter so indexes can help you](cards/filter-so-indexes-can-help-you.md)
- `col = $1 OR $1 IS NULL`, one query that handles every combination of optional filters → [Only search what was asked for](cards/only-search-what-was-asked-for.md)
- A PL/pgSQL variable in `WHERE`, `plan_cache_mode`, prepared statements that run fast then slow → [Variables don't hide their values. Generic plans do.](cards/variables-don-t-hide-their-values.md)
- `DATE_TRUNC`, `EXTRACT`, `AT TIME ZONE` or a cast to `date` on a column, `BETWEEN` on a timestamp column → [Convert the search value, not the column](cards/convert-the-search-value-not-the-column.md)
- `STRING_TO_ARRAY`, comma-separated list parameters, `IN` lists built in the app, a temp table loaded just to hold a list → [Pass lists as arrays](cards/pass-lists-as-arrays.md)
- `OR` in a join's `ON` clause → [Index both sides of an OR join, then split it](cards/index-both-sides-of-an-or-join-then-split-it.md)
- `LEFT JOIN ... WHERE x.col IS NULL`, `NOT IN (SELECT ...)` → [NOT EXISTS says what you mean](cards/not-exists-says-what-you-mean.md)
- `UNION` or `UNION ALL` → [UNION ALL isn't always faster](cards/union-all-isn-t-always-faster.md)
- A CTE referenced more than once, `MATERIALIZED` or `NOT MATERIALIZED`, a long chain of them → [CTEs aren't temp tables](cards/ctes-aren-t-temp-tables.md)
- `CREATE TEMPORARY TABLE` followed by queries against it with no `ANALYZE` → [Temp tables don't know what's in them](cards/temp-tables-don-t-know-what-s-in-them.md)
- PL/pgSQL functions in a `SELECT` list or `WHERE`, `LANGUAGE sql` functions, missing or wrong `IMMUTABLE`/`STABLE` labels → [Most functions hide their work](cards/most-functions-hide-their-work.md)
- A plan with a Seq Scan on the inner side of a Nested Loop, or a Limit over an Index Scan with a big `Rows Removed by Filter` → [A Seq Scan inside a loop is an index you didn't create](cards/a-seq-scan-inside-a-loop-is-an-index-you-didn-t-create.md), [A Limit over a filtered index scan means a missing index](cards/a-limit-over-a-filtered-index-scan-means-a-missing-index.md)
- Application code that builds parameters: driver type choices, `text` parameters against `integer` or `varchar` columns, Python `datetime` against `timestamptz`, `timestamp` mixed with `timestamptz` → [The app picks your parameter types](cards/the-app-picks-your-parameter-types.md)
- A filter on two columns that move together (city and zip, make and model) with a bad row estimate, `CREATE STATISTICS` → [Correlated columns need extended statistics](cards/correlated-columns-need-extended-statistics.md)
- A connection per request, a pool size in the hundreds, `SET`, `PREPARE`, `LISTEN` or advisory locks behind PgBouncer → [Every connection is a process](cards/every-connection-is-a-process.md)
- `pg_hint_plan` comments, `SET enable_*` in application code, `pg_plan_advice` → [Plan advice, not hints](cards/plan-advice-instead-of-hints.md)
- Any change to a query that already runs in production → [Look before you touch](cards/look-before-you-touch.md), [Know how it runs today](cards/know-how-it-runs-today.md), [Dev lied to you](cards/dev-lied-to-you.md)

### Queries that change data

- `BEGIN` with no matching `COMMIT` on some path, driver autocommit off, `idle in transaction` sessions: report these first, per [First: an open transaction](#first-an-open-transaction) → [Transactions you didn't know you opened](cards/transactions-you-didn-t-know-you-opened.md), [Long transactions keep dead rows around](cards/long-transactions-keep-dead-rows-around.md)
- Loops, one `INSERT` per row, a function called once per row, `executemany` without batching, no `COPY` for bulk loads → [Think in batches](cards/think-in-batches.md)
- Slow reads, calculations or calls out to anything else between `BEGIN` and `COMMIT`; `SELECT ... FOR UPDATE`; no `lock_timeout` → [Locks last as long as the transaction](cards/locks-last-as-long-as-the-transaction.md)
- `SELECT` then `INSERT` or `UPDATE` based on what it found, `UPDATE` then `INSERT` if no rows → [Upserts break under concurrency](cards/upserts-break-under-concurrency.md)
- A rule that spans rows (at least one left, a total under a limit) checked with a `SELECT` before the write, `SERIALIZABLE` without a retry loop → [SERIALIZABLE means retry](cards/serializable-means-retry.md)
- `MERGE` → [What MERGE does better](cards/what-merge-does-better.md), [MERGE's fine print](cards/merge-s-fine-print.md), [Upserts break under concurrency](cards/upserts-break-under-concurrency.md)
- `SELECT ... LIMIT 1` then an `UPDATE` to claim a row, `FOR UPDATE` without `SKIP LOCKED` on a job table → [Claim it in one statement](cards/claim-it-in-one-statement.md)
- `EXCEPTION` blocks in PL/pgSQL, especially inside loops, retry loops inside a function → [Know what you'll do with the error first](cards/know-what-you-ll-do-with-the-error-first.md)
- `CREATE TRIGGER ... FOR EACH ROW`, writes to a table that has one, triggers that query other tables → [Row triggers run once per row](cards/row-triggers-run-once-per-row.md)
- `SELECT MAX(id)` after an insert, re-reading rows just written, `currval()` or `lastval()` → [Don't ask twice](cards/don-t-ask-twice.md)
- A changed column list on a view, function or query other code reads → [Mind your query consumers](cards/mind-your-query-consumers.md)

### Tables

- `text` or `varchar` for numbers and dates, `numeric` where `integer` or `bigint` fits, a column type that doesn't match what it's compared to → [Types are a performance feature](cards/types-are-a-performance-feature.md)
- `serial` or `integer` identity on a table that could reach billions of rows, random `uuid` keys (`gen_random_uuid()`), `CLUSTER` → [Choose your key on purpose](cards/choose-your-key-on-purpose.md)
- A table that's loaded, worked on and emptied over and over, `UNLOGGED`, `TRUNCATE` and reload → [Staging tables can skip the WAL](cards/staging-tables-can-skip-the-wal.md)
- A new table filled with `CREATE TABLE ... AS`, `COPY` or `INSERT ... SELECT` and renamed into place with `ALTER TABLE ... RENAME`, no `ANALYZE` before the rename → [Analyze before you swap](cards/analyze-before-you-swap.md)
- A big table that only grows, queried by date ranges, with a B-tree on the date column → [Big append-only tables want BRIN](cards/big-append-only-tables-want-brin.md)
- Columns left nullable or unconstrained, `CHECK` constraints expected to speed up queries, `NOT VALID` constraints never validated, foreign key columns with no index → [Constraints help the planner](cards/constraints-help-the-optimizer.md)
- One very wide table, or a table split into several narrow ones → [Normalize until it hurts, then measure](cards/normalize-until-it-hurts-then-measure.md)
- `DELETE ... WHERE date_column < ...` to purge or archive old rows → [Move partitions, not rows](cards/move-partitions-not-rows.md)
- `is_deleted` or similar flags → [Soft deletes are a filter on every query](cards/soft-deletes-are-a-filter-on-every-query.md)
- `jsonb` or `json` columns, queries that filter on keys inside them → [jsonb is a column, not a schema](cards/jsonb-is-a-column-not-a-schema.md)
- `ALTER TABLE ... ADD COLUMN`, especially with a volatile default → [Some ALTERs are free. Some aren't.](cards/some-alters-are-free-some-aren-t.md)
- `ALTER TABLE ... ALTER COLUMN ... TYPE` → [The most dangerous ALTER](cards/the-most-dangerous-alter.md)
- Autovacuum settings, `INDEX_CLEANUP`, a table with millions of updates or deletes a day → [Vacuum has to keep up](cards/vacuum-has-to-keep-up.md)

### Indexes

- `CREATE INDEX` without `CONCURRENTLY`, `REINDEX`, or `DROP INDEX` in a deploy script for a live table, `VACUUM FULL`, an index rebuilt on a schedule because it keeps bloating → [Index work on a live table](cards/index-work-on-a-live-table.md)
- A new index from a tool's suggestion → [Audit before you add](cards/audit-before-you-add.md), [Key order decides the seek](cards/key-order-decides-the-seek.md), [Widen before you add](cards/widen-before-you-add.md)
- A new index whose leading keys match an existing one → [Widen before you add](cards/widen-before-you-add.md), [Merge the near-duplicates](cards/merge-the-near-duplicates.md)
- An equality and a range predicate on the same index's keys, or a range column first → [Key order decides the seek](cards/key-order-decides-the-seek.md)
- `ORDER BY` columns sitting in `INCLUDE` → [Keys sort. Includes ride along.](cards/keys-sort-includes-ride-along.md)
- `LIKE '%...'`, full-text search, arrays or `jsonb` containment, ranges and overlaps, on a B-tree or no index → [Pick the index type](cards/pick-the-index-type.md)
- `CREATE INDEX ... WHERE` → [Partial indexes need to see the filter](cards/filtered-indexes-need-to-see-the-filter.md)
- An expression in `WHERE` across two columns or inside a function, like `LOWER(email) = ...` → [Index the expression itself](cards/index-the-expression-with-a-computed-column.md)
- `CREATE MATERIALIZED VIEW`, `REFRESH MATERIALIZED VIEW` → [Materialized views are a snapshot](cards/materialized-views-are-a-snapshot.md)
- Large `text`, `bytea` or `jsonb` values, `SET COMPRESSION`, `default_toast_compression` → [Postgres compresses values, not pages](cards/start-with-page-compression.md)
- An index on a write-heavy table, or on a column the workload updates → [The write tax](cards/the-write-tax.md)
- `DROP INDEX` because `idx_scan` is 0 → [Unused since when?](cards/unused-since-when.md), [Save the definition, then drop](cards/disable-then-drop.md)

## Reporting

Order the findings by what they cost the user, worst first:

1. Wrong or lost data: upserts and `MERGE` under concurrency, rules checked with a read before a write, transactions left open, errors that leave work half done, `WHEN NOT MATCHED BY SOURCE` on a partial feed.
2. Blocking and bloat: long transactions, locks held across slow work, `ALTER` or index work on a live table, vacuum held back.
3. Speed: everything else.

For each finding:

- **Where:** the file and line, or the statement.
- **Card:** its title, linked.
- **Do:** the card's action, applied to this code.
- **Costs:** the trade-off from the card that matters most here.
- **Check:** what you couldn't confirm from the code (a plan, `pg_stat_statements` numbers, index usage, row counts, the version), or "nothing".

Keep to what the cards back. If you spot something else, list it separately and say no card covers it.

## The map

### A query

Check for an open transaction first (see above).

#### It reads data: a new query

- How much data are you asking for? *(SELECT *, wide rows)* → [Ask for less](cards/ask-for-less.md)
- Does a sort or hash spill to disk? *(Sort Method: external merge, Batches above 1, temp files in the log)* → [Raise work_mem for one role](cards/raise-work-mem-for-one-role.md)
- Showing results a page at a time? *(OFFSET and LIMIT, ROW_NUMBER, page 1 of 10,000)* → [Find the page, then fetch the rows](cards/find-the-page-then-fetch-the-rows.md)
- How are you filtering? *(Functions on columns, mismatched types, wildcards)* → [Filter so indexes can help you](cards/filter-so-indexes-can-help-you.md)
- Is it a search with optional filters? *(Any combination of parameters, where NULL means "don't filter on this")* → [Only search what was asked for](cards/only-search-what-was-asked-for.md)
- Filtering on a variable in PL/pgSQL? *(DECLARE v_x ...; then WHERE column = v_x)* → [Variables don't hide their values. Generic plans do.](cards/variables-don-t-hide-their-values.md)
- Filtering by date or time zone? *(date_trunc, AT TIME ZONE, or BETWEEN on a timestamp column)* → [Convert the search value, not the column](cards/convert-the-search-value-not-the-column.md)
- Passing in a list of values? *(Comma-separated strings, arrays, temp tables)* → [Pass lists as arrays](cards/pass-lists-as-arrays.md)
- Joining on one column OR another? *(ON u.id = p.owneruserid OR u.id = p.lasteditoruserid)* → [Index both sides of an OR join, then split it](cards/index-both-sides-of-an-or-join-then-split-it.md)
- Looking for rows with no match? *(LEFT JOIN ... IS NULL, NOT IN, NOT EXISTS)* → [NOT EXISTS says what you mean](cards/not-exists-says-what-you-mean.md)
- Combining results with UNION? *(UNION, UNION ALL, and the duplicates in between)* → [UNION ALL isn't always faster](cards/union-all-isn-t-always-faster.md)
- Reaching for a CTE or a temp table? *(When each one helps)* → [CTEs aren't temp tables](cards/ctes-aren-t-temp-tables.md)
- Loading a temp table? *(CREATE TEMPORARY TABLE for intermediate results)* → [Temp tables don't know what's in them](cards/temp-tables-don-t-know-what-s-in-them.md)
- Are you calling a function? *(PL/pgSQL, SQL functions, and their labels)* → [Most functions hide their work](cards/most-functions-hide-their-work.md)

#### It reads data: an existing query

- What plan does it have today? *(Will your change blow it up?)* → [Look before you touch](cards/look-before-you-touch.md)
- How does it run today? *(Calls, duration, timeouts, and errors)* → [Know how it runs today](cards/know-how-it-runs-today.md)
- Is a Seq Scan running inside a Nested Loop? *(Postgres reading a whole table for every outer row)* → [A Seq Scan inside a loop is an index you didn't create](cards/a-seq-scan-inside-a-loop-is-an-index-you-didn-t-create.md)
- Is there a Limit over an Index Scan with a Filter? *(ORDER BY ... LIMIT walking an index and throwing rows away)* → [A Limit over a filtered index scan means a missing index](cards/a-limit-over-a-filtered-index-scan-means-a-missing-index.md)
- Who else depends on this? *(Apps, reports, views, other functions)* → [Mind your query consumers](cards/mind-your-query-consumers.md)
- It worked in dev *(Row counts, parameters, statistics)* → [Dev lied to you](cards/dev-lied-to-you.md)
- Is application code sending it? *(ORMs, drivers, parameter types)* → [The app picks your parameter types](cards/the-app-picks-your-parameter-types.md)
- Is a long transaction holding up cleanup? *(MVCC, dead rows, and idle in transaction)* → [Long transactions keep dead rows around](cards/long-transactions-keep-dead-rows-around.md)
- Is a row estimate wildly off on a two-column filter? *(City and zip, make and model: columns that move together)* → [Correlated columns need extended statistics](cards/correlated-columns-need-extended-statistics.md)
- Going through a connection pooler? *(PgBouncer, max_connections, and session state)* → [Every connection is a process](cards/every-connection-is-a-process.md)
- Want to force a plan? *(Plan advice on 19, and what to try first)* → [Plan advice, not hints](cards/plan-advice-instead-of-hints.md)

#### It changes data

- Are you doing this row by row? *(Loops, one INSERT per row, calling a function per row)* → [Think in batches](cards/think-in-batches.md)
- How long are you holding locks? *(Every lock lasts until the transaction ends)* → [Locks last as long as the transaction](cards/locks-last-as-long-as-the-transaction.md)
- Could a transaction stay open by accident? *(Driver defaults, idle in transaction, errors)* → [Transactions you didn't know you opened](cards/transactions-you-didn-t-know-you-opened.md)
- Is it an upsert? *(Update it if it's there, insert it if it isn't)* → [Upserts break under concurrency](cards/upserts-break-under-concurrency.md)
- Does a rule span more than one row? *(At least one on call, totals that can't go over)* → [SERIALIZABLE means retry](cards/serializable-means-retry.md)
- Is it a MERGE? *(Or an upsert by any other name)* The chart asks "Are you sure you want to do this?" before going on:
  - Why MERGE at all? *(Two things it does that other statements don't)* → [What MERGE does better](cards/what-merge-does-better.md)
  - Is this an upsert? *(The upsert card lives on the write side. This jumps there.)* → [Upserts break under concurrency](cards/upserts-break-under-concurrency.md)
  - What's the catch? *(Concurrency, NOT MATCHED BY SOURCE, full scans)* → [MERGE's fine print](cards/merge-s-fine-print.md)
- Is the table a queue? *(Workers pulling the next job off a table)* → [Claim it in one statement](cards/claim-it-in-one-statement.md)
- What happens when it fails? *(Decide before you write an EXCEPTION block)* → [Know what you'll do with the error first](cards/know-what-you-ll-do-with-the-error-first.md)
- Is there a trigger on the table? *(Writing one, or modifying a table that has one)* → [Row triggers run once per row](cards/row-triggers-run-once-per-row.md)
- Do you need the rows you just changed? *(New identity values, archiving, before-and-after)* → [Don't ask twice](cards/don-t-ask-twice.md)

### A table

#### A new table

- What types are these columns, really? *(Numbers as text, numeric everywhere, dates as strings)* → [Types are a performance feature](cards/types-are-a-performance-feature.md)
- What's the key? *(Identity or UUID, integer or bigint)* → [Choose your key on purpose](cards/choose-your-key-on-purpose.md)
- Is it a staging table? *(Loaded, worked on, emptied, loaded again)* → [Staging tables can skip the WAL](cards/staging-tables-can-skip-the-wal.md)
- Loading a new table to swap in? *(CREATE TABLE AS, COPY, then a rename)* → [Analyze before you swap](cards/analyze-before-you-swap.md)
- Does it only grow, and get read by date range? *(Events, orders, logs: a month at a time out of years)* → [Big append-only tables want BRIN](cards/big-append-only-tables-want-brin.md)
- NULLs, defaults, constraints? *(They help plans too, some of them)* → [Constraints help the planner](cards/constraints-help-the-optimizer.md)
- One wide table or several narrow ones? *(When denormalizing is honest vs lazy)* → [Normalize until it hurts, then measure](cards/normalize-until-it-hurts-then-measure.md)
- Will old data get archived or purged in bulk? *(Months of history that age out on a schedule)* → [Move partitions, not rows](cards/move-partitions-not-rows.md)
- Will rows be deleted, or just marked? *(is_deleted flags, and the filter every query needs)* → [Soft deletes are a filter on every query](cards/soft-deletes-are-a-filter-on-every-query.md)
- Storing it as JSON? *(jsonb for data whose shape varies, and what it can't index)* → [jsonb is a column, not a schema](cards/jsonb-is-a-column-not-a-schema.md)

#### An existing table

- Adding a column *(Catalog-only, or a rewrite?)* → [Some ALTERs are free. Some aren't.](cards/some-alters-are-free-some-aren-t.md)
- Changing a data type *(The one that locks the table)* → [The most dangerous ALTER](cards/the-most-dangerous-alter.md)
- Touching indexes on a live table *(Building or dropping while people use it)* → [Index work on a live table](cards/index-work-on-a-live-table.md)
- Is vacuum keeping up? *(Dead rows, autovacuum thresholds, big tables)* → [Vacuum has to keep up](cards/vacuum-has-to-keep-up.md)

### An index

#### A new index

- Do you already have one that almost works? *(Widen vs add, near-duplicates)* → [Widen before you add](cards/widen-before-you-add.md)
- What order do the key columns go in? *(Why isn't Postgres using my index?)* → [Key order decides the seek](cards/key-order-decides-the-seek.md)
- Key columns or included columns? *(What each one costs)* → [Keys sort. Includes ride along.](cards/keys-sort-includes-ride-along.md)
- Is a B-tree the right kind? *(GIN, GiST, BRIN, and what each one is for)* → [Pick the index type](cards/pick-the-index-type.md)
- Indexing only some of the rows? *(Partial indexes: open tasks, active rows, non-NULL values)* → [Partial indexes need to see the filter](cards/filtered-indexes-need-to-see-the-filter.md)
- Filtering on an expression you can't rewrite? *(Math across two columns, LOWER(), function results)* → [Index the expression itself](cards/index-the-expression-with-a-computed-column.md)
- Pre-computing an aggregate? *(Materialized views, and keeping them current)* → [Materialized views are a snapshot](cards/materialized-views-are-a-snapshot.md)
- Should it be compressed? *(TOAST, lz4, and B-tree deduplication)* → [Postgres compresses values, not pages](cards/start-with-page-compression.md)
- What does this index cost to keep? *(The write tax nobody budgets for)* → [The write tax](cards/the-write-tax.md)

#### Existing indexes

- Which ones do queries use? *(Scan counts, and what the writes cost)* → [Audit before you add](cards/audit-before-you-add.md)
- Can these be merged? *(Consolidation without breaking the one query)* → [Merge the near-duplicates](cards/merge-the-near-duplicates.md)
- It says unused. Is it? *(Why three quiet weeks prove nothing)* → [Unused since when?](cards/unused-since-when.md)
- How do I drop one safely? *(Save the definition, then drop concurrently)* → [Save the definition, then drop](cards/disable-then-drop.md)
