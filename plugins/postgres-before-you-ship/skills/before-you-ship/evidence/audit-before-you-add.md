# Audit before you add: evidence

The card: [Audit before you add](../cards/audit-before-you-add.md)

Every index on a table, least-scanned first, with what it costs to keep:

```sql
SELECT
    s.indexrelname AS index_name,
    s.idx_scan,
    s.last_idx_scan,
    PG_SIZE_PRETTY(PG_RELATION_SIZE(s.indexrelid)) AS index_size,
    i.indisunique,
    i.indisprimary,
    t.n_tup_ins + t.n_tup_upd - t.n_tup_hot_upd AS table_writes_touching_indexes
FROM pg_stat_user_indexes AS s
JOIN pg_index AS i
  ON i.indexrelid = s.indexrelid
JOIN pg_stat_user_tables AS t
  ON t.relid = s.relid
WHERE s.schemaname = 'public'
AND   s.relname = 'posts'
ORDER BY
    s.idx_scan,
    PG_RELATION_SIZE(s.indexrelid) DESC;
```

On the test copy of the Stack Overflow 2010 database, `posts_parentid` and `posts_title` had never been scanned, with `last_idx_scan` NULL, while the primary key had been scanned 156,071 times. Unique and primary key indexes go on a separate list: they can be doing their job with a count of 0.

A DELETE doesn't touch the indexes at all, so it's left out, and vacuum removes their entries later. The last column is an estimate of the pressure, not a count of index writes.
