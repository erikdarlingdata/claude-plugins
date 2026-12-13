# Pass lists as arrays: evidence

The card: [Pass lists as arrays](../cards/pass-lists-as-arrays.md)

On the Stack Overflow 2010 database. One busy user and 99 quiet ones, the way an app might send them. The `\gset` stores the string in a psql variable, standing in for the app:

```sql
SELECT
    STRING_AGG(CAST(x.owneruserid AS text), ',') AS user_list
FROM
(
    SELECT
        22656 AS owneruserid

    UNION ALL

    (
        SELECT DISTINCT
            p.owneruserid
        FROM public.posts AS p
        WHERE p.owneruserid BETWEEN 100000 AND 100400
        LIMIT 99
    )
) AS x \gset
```

Two ways to use it as an array, counting the comments on those users' posts:

```sql
/*= ANY on the array*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS comments
FROM public.posts AS p
JOIN public.comments AS c
  ON c.postid = p.id
WHERE p.owneruserid = ANY (CAST(STRING_TO_ARRAY(:'user_list', ',') AS integer[]));

/*The array unnested into a join*/
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS comments
FROM UNNEST(CAST(STRING_TO_ARRAY(:'user_list', ',') AS integer[])) AS l(owneruserid)
JOIN public.posts AS p
  ON p.owneruserid = l.owneruserid
JOIN public.comments AS c
  ON c.postid = p.id;
```

On **Postgres 19**, `= ANY` estimated 20,847 posts for the 13,285 there were, and used a parallel bitmap scan of the `owneruserid` index. The join estimated 100 rows out of the unnest and 11,096 posts, and nested-looped into the index. Both found 24,567 comments with about 54,000 buffers, in 95 to 160 ms warm.

A prepared statement that takes the array as a parameter. Run the `EXECUTE` five times, then look at the sixth:

```sql
PREPARE
    comments_for_users (integer[])
AS
SELECT
    COUNT(*) AS comments
FROM public.posts AS p
JOIN public.comments AS c
  ON c.postid = p.id
WHERE p.owneruserid = ANY ($1);

EXECUTE comments_for_users (CAST(STRING_TO_ARRAY(:'user_list', ',') AS integer[]));
EXECUTE comments_for_users (CAST(STRING_TO_ARRAY(:'user_list', ',') AS integer[]));
EXECUTE comments_for_users (CAST(STRING_TO_ARRAY(:'user_list', ',') AS integer[]));
EXECUTE comments_for_users (CAST(STRING_TO_ARRAY(:'user_list', ',') AS integer[]));
EXECUTE comments_for_users (CAST(STRING_TO_ARRAY(:'user_list', ',') AS integer[]));

EXPLAIN (ANALYZE, BUFFERS)
EXECUTE comments_for_users (CAST(STRING_TO_ARRAY(:'user_list', ',') AS integer[]));
```

The first five runs were planned with the values in them. The sixth used the generic plan, with `Index Cond: (owneruserid = ANY ($1))`. It estimated 1,109 posts for the 13,285 there were, low but still an Index Scan into a nested loop, and it found the same 24,567 comments.

The same list in a temp table:

```sql
CREATE TEMPORARY TABLE
    user_list
(
    owneruserid integer PRIMARY KEY
);

INSERT INTO
    user_list
(
    owneruserid
)
SELECT DISTINCT
    CAST(x AS integer)
FROM UNNEST(STRING_TO_ARRAY(:'user_list', ',')) AS x
WHERE x <> '';

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS comments
FROM user_list AS l
JOIN public.posts AS p
  ON p.owneruserid = l.owneruserid
JOIN public.comments AS c
  ON c.postid = p.id;

ANALYZE user_list;
```

Before `ANALYZE`, the planner guessed 2,550 rows, because it assumes at least 10 pages for a table that's never been analyzed. It hashed the list, scanned all 3.68 million posts to probe it, sorted the matches, and merge joined against the whole comments index: 1.9 to 2 seconds. After `ANALYZE`, run the same query again: 100 rows, an index lookup per user, 87 ms.

And what a stray comma does:

```sql
SELECT
    CAST(STRING_TO_ARRAY('1,2,,3,', ',', '') AS integer[]) AS null_for_empty,
    ARRAY_REMOVE(CAST(STRING_TO_ARRAY('1,2,,3,', ',', '') AS integer[]), NULL) AS cleaned;
```

`{1,2,NULL,3,NULL}` and `{1,2,3}`. Without the third argument, the cast fails with `invalid input syntax for type integer: ""`.

```sql
DEALLOCATE comments_for_users;

DROP TABLE user_list; /*If you're following along*/
```
