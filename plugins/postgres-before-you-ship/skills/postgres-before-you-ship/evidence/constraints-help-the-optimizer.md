# Constraints help the planner: evidence

The card: [Constraints help the planner](../cards/constraints-help-the-optimizer.md)

On the Stack Overflow 2010 database. Join removal, with `users.id` as the primary key:

```sql
EXPLAIN
SELECT
    p.id,
    p.score
FROM public.posts AS p
LEFT JOIN public.users AS u
  ON u.id = p.owneruserid
WHERE p.id < 1000;
```

The plan is a lone Index Scan on posts. The query takes nothing from users, and a unique key means the LEFT JOIN can't add or remove rows, so Postgres drops it. Against a copy of users with a plain, non-unique index on `id`, the same query kept a Nested Loop Left Join.

A `CHECK` constraint and an impossible value:

```sql
CREATE TABLE
    public.orders_ck
(
    order_id integer PRIMARY KEY,
    status smallint NOT NULL
        CHECK (status IN (1, 2, 3)),
    filler char(200) NOT NULL DEFAULT 'x'
);

INSERT INTO
    public.orders_ck
(
    order_id,
    status
)
SELECT
    g.i,
    g.i % 3 + 1
FROM GENERATE_SERIES(1, 1000000) AS g(i);

VACUUM ANALYZE public.orders_ck;

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS orders
FROM public.orders_ck AS o
WHERE o.status = 9;

SET constraint_exclusion = on;

/*Run the EXPLAIN again*/

RESET constraint_exclusion;
```

At the default, `partition`, Postgres scanned all million rows, 30,000 buffers, to return 0. With `on`, the plan was `One-Time Filter: false`, and it read nothing.

Adding a constraint to a table people are using. The next tests use a second table with five million rows, so the scan is long enough to see:

```sql
CREATE TABLE
    public.orders_big
(
    order_id integer PRIMARY KEY,
    status smallint NOT NULL
);

INSERT INTO
    public.orders_big
(
    order_id,
    status
)
SELECT
    g.i,
    g.i % 3 + 1
FROM GENERATE_SERIES(1, 5000000) AS g(i);

VACUUM ANALYZE public.orders_big;
```

A plain `ADD CONSTRAINT ... CHECK` scans the table while it holds an `ACCESS EXCLUSIVE` lock. With `\timing` on, a second session read one row while the scan ran:

```sql
/*Session 1*/
ALTER TABLE
    public.orders_big
ADD CONSTRAINT
    ck_status
CHECK (status IN (1, 2, 3));
```

```sql
/*Session 2*/
SELECT
    o.status
FROM public.orders_big AS o
WHERE o.order_id = 1;
```

The scan took 0.75 seconds, and the SELECT waited for the whole of it. Drop the constraint, and add it the careful way:

```sql
ALTER TABLE
    public.orders_big
DROP CONSTRAINT
    ck_status;

/*Fast, but takes a brief exclusive lock, so keep the transaction short*/
ALTER TABLE
    public.orders_big
ADD CONSTRAINT
    ck_status
CHECK (status IN (1, 2, 3))
NOT VALID;
```

The `NOT VALID` step took a millisecond or so, and a SELECT in a second session got through. The planner can't rely on the constraint yet, though. With `constraint_exclusion` on, a query for an impossible status still scanned the table:

```sql
SET constraint_exclusion = on;

EXPLAIN (COSTS OFF)
SELECT
    COUNT(*) AS orders
FROM public.orders_big AS o
WHERE o.status = 9;
```

That plan was a Parallel Seq Scan with `Filter: (status = 9)`. Now validate it, with the same two sessions:

```sql
/*Session 1: scans the table, without blocking reads or writes*/
ALTER TABLE
    public.orders_big
VALIDATE CONSTRAINT
    ck_status;
```

```sql
/*Session 2*/
SELECT
    o.status
FROM public.orders_big AS o
WHERE o.order_id = 1;
```

The validate did the same scan, and the SELECT ran in about 1 ms. Run the `EXPLAIN` for status 9 again, and the plan became `One-Time Filter: false`.

The same two steps work for foreign keys. Foreign keys also have a cost on the parent side. Every delete of a parent row looks for children, and without an index on the child's foreign key column, that's a scan of the child table for each one:

```sql
CREATE TABLE
    public.parent
(
    id integer PRIMARY KEY
);

CREATE TABLE
    public.child
(
    id integer PRIMARY KEY,
    parent_id integer NOT NULL REFERENCES public.parent (id)
);

INSERT INTO
    public.parent
(
    id
)
SELECT
    g.i
FROM GENERATE_SERIES(1, 100000) AS g(i);

/*Parents 1 to 100 get no children*/
INSERT INTO
    public.child
(
    id,
    parent_id
)
SELECT
    g.i,
    g.i % 99900 + 101
FROM GENERATE_SERIES(1, 1000000) AS g(i);

VACUUM ANALYZE public.parent;
VACUUM ANALYZE public.child;

BEGIN;

EXPLAIN (ANALYZE, COSTS OFF)
DELETE FROM
    public.parent
WHERE id <= 100;

ROLLBACK;

CREATE INDEX
    child_parent_id
ON public.child
    (parent_id);

BEGIN;

EXPLAIN (ANALYZE, COSTS OFF)
DELETE FROM
    public.parent
WHERE id <= 100;

ROLLBACK;
```

Deleting 100 parent rows out of 100,000, with a million child rows, took 3.3 seconds without the index, all of it in the foreign key's trigger (100 calls), and 2 ms with it.

```sql
DROP TABLE public.orders_ck, public.orders_big, public.child, public.parent; /*If you're following along*/
```
