# Merge the near-duplicates: evidence

The card: [Merge the near-duplicates](../cards/merge-the-near-duplicates.md)

On the Stack Overflow 2010 database, add three indexes to posts next to the shipped `(owneruserid)` one: a wide one, one with an included column, and a second `(owneruserid)` under another name:

```sql
CREATE INDEX
    posts_owner_created
ON public.posts
    (owneruserid, creationdate);

CREATE INDEX
    posts_owner_incl
ON public.posts
    (owneruserid)
INCLUDE
    (score);

CREATE INDEX
    posts_owneruserid_dup
ON public.posts
    (owneruserid);
```

Indexes on the same table that lead with the same column, and which pairs are identical apart from the name:

```sql
SELECT
    CAST(a.indexrelid AS regclass) AS index_name,
    CAST(b.indexrelid AS regclass) AS overlaps_with,
    b.indisunique AS overlap_is_unique,
    PG_GET_INDEXDEF(a.indexrelid) AS definition,
    PG_SIZE_PRETTY(PG_RELATION_SIZE(a.indexrelid)) AS size,
    REGEXP_REPLACE(PG_GET_INDEXDEF(a.indexrelid), 'INDEX \S+ ON', '') =
        REGEXP_REPLACE(PG_GET_INDEXDEF(b.indexrelid), 'INDEX \S+ ON', '') AS exact_duplicate
FROM pg_index AS a
JOIN pg_index AS b
  ON  b.indrelid = a.indrelid
  AND b.indexrelid <> a.indexrelid
  AND a.indkey[0] = b.indkey[0]
WHERE a.indrelid = CAST('public.posts' AS regclass)
AND   NOT a.indisunique
ORDER BY
    index_name,
    overlaps_with;
```

The sizes came back as 29 MB for `(owneruserid)`, 111 MB for `(owneruserid, creationdate)` and 80 MB for `(owneruserid) INCLUDE (score)`. The narrow index is small because B-tree deduplication squeezes its repeated values, and the index with `INCLUDE` columns can't be deduplicated, so adding one included column nearly tripled it. Folding the narrow index into the wide one saves 29 MB of the 140 MB the pair takes (29 MB plus 111 MB).

With those three extra indexes on posts, a second `(owneruserid)` under another name came back with `exact_duplicate` true against the original: drop either one. The other overlaps share only their first column, so read the definitions before merging: a partial index, an expression, or a different index type can make two that look alike behave differently.

`exact_duplicate` compares the whole definition with the name taken out, so included columns, expressions, `WHERE` clauses, operator classes, sort order, and index type all have to match.

`overlap_is_unique` is true when the index in `overlaps_with` is unique. Don't fold that one away. On a test table with a unique index on `(a)` and a plain one on `(a, b)`, dropping the unique one let two rows with the same `a` in. As a unique index on `(a) INCLUDE (b)`, it still rejected the second row with `duplicate key value violates unique constraint`.

```sql
DROP INDEX public.posts_owner_created, public.posts_owner_incl, public.posts_owneruserid_dup; /*If you're following along*/
```
