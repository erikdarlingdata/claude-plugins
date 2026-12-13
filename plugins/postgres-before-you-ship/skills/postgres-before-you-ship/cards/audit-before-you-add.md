# Audit before you add

Where it sits in the chart: An index > Existing indexes > "Which ones do queries use?" (Scan counts, and what the writes cost)

Postgres keeps score in `pg_stat_user_indexes`: how many times each index was scanned, and since **Postgres 16**, when it last was (`last_idx_scan`). Writes aren't counted per index, because every insert, and every update that isn't HOT, writes to every index on the table, except a partial index the row doesn't match. `pg_stat_user_tables` has those counts for the table as a whole. Most tables that collect indexes for years carry several that are all writes and no reads.

Adding every index a tool suggests, with no regard for what already exists, is lazy. Worse, it teaches you nothing about index design.

## What it costs

The audit is a query. The savings are the writes, WAL, backup space, and vacuum time the dead indexes were burning.

## What it risks

Zero scans isn't always zero use. A unique index enforces its rule, and tells the planner the values are unique, without counting a scan: a query whose LEFT JOIN to users was removed because of `pk_users__id` left that index's `idx_scan` unchanged. Reads on a standby only show up in that standby's own counts. And an expression index gives the planner statistics on its expression, so dropping one can change estimates for queries that never scanned it. [Unused since when?](unused-since-when.md) covers how far back the counts go.

## How fast it works

About an afternoon per table.

## When it backfires

Reading high write counts as "this table's indexes are busy." Writes are what the indexes cost you.

## Evidence

Demo code and measurements: [evidence/audit-before-you-add.md](../evidence/audit-before-you-add.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: pg_stat_all_indexes](https://www.postgresql.org/docs/current/monitoring-stats.html#MONITORING-PG-STAT-ALL-INDEXES-VIEW)
- [PostgreSQL documentation: pg_stat_all_tables](https://www.postgresql.org/docs/current/monitoring-stats.html#MONITORING-PG-STAT-ALL-TABLES-VIEW)
