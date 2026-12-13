# Unused since when?

Where it sits in the chart: An index > Existing indexes > "It says unused. Is it?" (Why three quiet weeks prove nothing)

`idx_scan` counts from whenever the statistics last started over, and that happens when:

- the server crashes or is shut down in immediate mode (a clean restart keeps them)
- someone runs `pg_stat_reset()` or resets one table's or index's counters
- the index is dropped and created again, since the new one starts at 0
- the server is upgraded to a new major version with `pg_upgrade`
- the database is restored from a backup, or a standby is promoted, since standbys keep counts of their own

"Unused" is only meaningful with a start date attached. An index with zero scans since last Tuesday's failover tells you about one week of one month of one workload. `last_idx_scan` (**Postgres 16** and later) helps: a date from three months ago says more than a count.

## What it costs

Checking when the counts started costs one query. Skipping it costs whatever the quarter-end report was worth.

## What it risks

Fourteen days is the minimum, because under two weeks the stats aren't representative, and longer is better. Under one, don't make unused-index decisions at all, and deduping exact overlaps is the only call the data supports. The reporting queries that run four times a year are exactly the ones with dedicated indexes, and exactly the ones a short window misses.

## How fast it works

One query, below. On **Postgres 19**, each index also carries its own `stats_reset` time, filled in when its counters are reset by themselves. **Postgres 18** has no such column, so the database-wide reset time and the server's last crash are all you get.

## When it backfires

Counts that vanish without anyone resetting them. In the test, an index with 2 scans showed 0 after the server was killed and recovered, and kept its count through a clean restart. `REINDEX CONCURRENTLY` kept the count too, but a drop and create would have started over.

## Evidence

Demo code and measurements: [evidence/unused-since-when.md](../evidence/unused-since-when.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: The Cumulative Statistics System](https://www.postgresql.org/docs/current/monitoring-stats.html)
- [PostgreSQL documentation: Statistics Functions (resets)](https://www.postgresql.org/docs/current/monitoring-stats.html#MONITORING-STATS-FUNCTIONS)
