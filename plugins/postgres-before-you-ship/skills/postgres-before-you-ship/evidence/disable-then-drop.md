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

Testing the drop inside a transaction is tempting, because the rollback puts the index back. In session 1, drop the index in a transaction, look at the plan, and leave it open for 3 seconds:

```sql
/*Session 1*/
BEGIN;

DROP INDEX public.posts_title;

EXPLAIN
SELECT
    p.id
FROM public.posts AS p
WHERE p.title = 'x';

ROLLBACK; /*3 seconds later*/
```

In session 2, with `\timing` on, read one row of posts while session 1 is open:

```sql
/*Session 2*/
SELECT
    p.id
FROM public.posts AS p
WHERE p.id = 1;
```

The read waited 1.8 seconds, until session 1 rolled back, because the DROP holds an exclusive lock on the table. After the rollback the index was still there.
