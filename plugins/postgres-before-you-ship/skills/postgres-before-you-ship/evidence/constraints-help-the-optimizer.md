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

Adding a constraint to a table people are using:

```sql
/*Fast, but takes a brief exclusive lock, so keep the transaction short*/
ALTER TABLE
    public.orders_ck
ADD CONSTRAINT
    ck_status_not_zero
CHECK (status <> 0)
NOT VALID;

/*Scans the table, without blocking reads or writes*/
ALTER TABLE
    public.orders_ck
VALIDATE CONSTRAINT
    ck_status_not_zero;
```

The same two steps work for foreign keys.

```sql
DROP TABLE public.orders_ck; /*If you're following along*/
```
