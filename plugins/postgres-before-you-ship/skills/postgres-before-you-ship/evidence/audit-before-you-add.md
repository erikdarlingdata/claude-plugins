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

A count of 0 doesn't mean an index does nothing. Here is a `LEFT JOIN` to users that selects nothing from users, on the Stack Overflow 2010 database. The planner can leave the join out only if it can prove the join never adds or drops a row. The primary key on `users.id` proves that:

```sql
SELECT
    s.idx_scan
FROM pg_stat_user_indexes AS s
WHERE s.indexrelname = 'pk_users__id'; /*note the count*/

EXPLAIN (COSTS OFF)
SELECT
    p.id,
    p.score
FROM public.posts AS p
LEFT JOIN public.users AS u
  ON u.id = p.owneruserid
WHERE p.owneruserid = 22656;
```

The plan was one Index Scan on `posts_owneruserid`, and users wasn't in it. Running the query (11,303 rows) and reading the count again gave the same number. Joining on `u.reputation = p.score` instead, which has an ordinary index and no uniqueness, kept the join as a Nested Loop Left Join.

The same thing on two small tables of your own shows which kinds of index count:

```sql
CREATE TABLE public.j_parent (id integer NOT NULL, name text);

CREATE TABLE public.j_child (id integer PRIMARY KEY, parent_id integer);

INSERT INTO
    public.j_parent
(
    id,
    name
)
SELECT
    g.i,
    'p'
FROM GENERATE_SERIES(1, 1000) AS g(i);

INSERT INTO
    public.j_child
(
    id,
    parent_id
)
SELECT
    g.i,
    g.i
FROM GENERATE_SERIES(1, 1000) AS g(i);

ANALYZE public.j_parent;

ANALYZE public.j_child;

EXPLAIN (COSTS OFF)
SELECT
    c.id
FROM public.j_child AS c
LEFT JOIN public.j_parent AS p
  ON p.id = c.parent_id;
```

With no index on `j_parent.id` that was a Hash Left Join. A plain index on it changed nothing:

```sql
CREATE INDEX j_parent_id ON public.j_parent (id);

EXPLAIN (COSTS OFF)
SELECT
    c.id
FROM public.j_child AS c
LEFT JOIN public.j_parent AS p
  ON p.id = c.parent_id;
```

Same Hash Left Join. A unique index made the join disappear, and the plan was a Seq Scan on `j_child` alone:

```sql
DROP INDEX public.j_parent_id;

CREATE UNIQUE INDEX j_parent_id ON public.j_parent (id);

EXPLAIN (COSTS OFF)
SELECT
    c.id
FROM public.j_child AS c
LEFT JOIN public.j_parent AS p
  ON p.id = c.parent_id;
```

A primary key on `j_parent.id` gave the same result. An inner join on the same key kept the join, because it can drop rows. This was the same on **Postgres 19** and **Postgres 18**.

```sql
DROP TABLE public.j_parent, public.j_child; /*If you're following along*/
```
