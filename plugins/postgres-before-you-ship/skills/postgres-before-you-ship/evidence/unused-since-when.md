# Unused since when?: evidence

The card: [Unused since when?](../cards/unused-since-when.md)

When the counts started, database-wide, and when the server last started:

```sql
SELECT
    d.stats_reset,
    PG_POSTMASTER_START_TIME() AS server_started
FROM pg_stat_database AS d
WHERE d.datname = CURRENT_DATABASE();
```

A NULL `stats_reset` means nobody has reset them since the database was created, or since the last crash wiped them. The server log has the crashes: look for `database system was not properly shut down`.

Per index, on **Postgres 19**:

```sql
SELECT
    s.indexrelname,
    s.idx_scan,
    s.last_idx_scan,
    s.stats_reset
FROM pg_stat_user_indexes AS s
WHERE s.relname = 'badges';
```

After `pg_stat_reset_single_table_counters()` on `pk_badges__id`, its count went from 10 to 0 and `stats_reset` showed the time it happened. On 18, drop `s.stats_reset` from the query.
