# Index work on a live table: evidence

The card: [Index work on a live table](../cards/index-work-on-a-live-table.md)

Finding invalid indexes left by builds that failed:

```sql
SELECT
    CAST(i.indexrelid AS regclass) AS index_name,
    CAST(i.indrelid AS regclass) AS table_name
FROM pg_index AS i
WHERE NOT i.indisvalid;
```

Building, rebuilding, and dropping without blocking writes:

```sql
CREATE INDEX CONCURRENTLY
    posts_creationdate
ON public.posts
    (creationdate);

REINDEX INDEX CONCURRENTLY public.posts_creationdate;

DROP INDEX CONCURRENTLY public.posts_creationdate;
```

Each one runs as its own statement, outside `BEGIN`. A build that's waiting shows up in `pg_stat_progress_create_index`, and the phase says what it's waiting for. Builds go faster with more `maintenance_work_mem` and `max_parallel_maintenance_workers`, set for the session that runs them.

And on **Postgres 19**, for a table that's grown full of dead space:

```sql
REPACK (CONCURRENTLY) public.badges;
```

**Postgres 18** doesn't have `REPACK`, and rejects it as a syntax error.
