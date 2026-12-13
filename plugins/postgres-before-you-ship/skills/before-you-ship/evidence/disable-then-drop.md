# Save the definition, then drop: evidence

The card: [Save the definition, then drop](../cards/disable-then-drop.md)

Save the definitions of the indexes you're about to drop:

```sql
SELECT
    CAST(s.indexrelid AS regclass) AS index_name,
    PG_GET_INDEXDEF(s.indexrelid) || ';' AS recreate_with
FROM pg_stat_user_indexes AS s
JOIN pg_index AS i
  ON i.indexrelid = s.indexrelid
WHERE s.relname = 'posts'
AND   s.idx_scan = 0
AND   NOT i.indisunique;
```

On the test copy, that returned `CREATE INDEX posts_title ON public.posts USING btree (title);` and the same for `posts_parentid`. Add `CONCURRENTLY` after `INDEX` when you use it on a live table. Then drop:

```sql
DROP INDEX CONCURRENTLY public.posts_title;

/*If something screams*/
CREATE INDEX CONCURRENTLY posts_title ON public.posts USING btree (title);
```

Neither statement can run inside a transaction block. Check `pg_index.indisvalid` afterward, the way [Index work on a live table](../cards/index-work-on-a-live-table.md) shows, in case the rebuild failed partway.
