# The app picks your parameter types: evidence

The card: [The app picks your parameter types](../cards/the-app-picks-your-parameter-types.md)

A million orders, with an index on `customer_id` and one on `created_at`:

```sql
CREATE TABLE
    public.orders
(
    order_id integer GENERATED ALWAYS AS IDENTITY
        PRIMARY KEY,
    customer_id integer NOT NULL,
    created_at timestamptz NOT NULL,
    total numeric(12,2) NOT NULL
);

INSERT INTO
    public.orders
(
    customer_id,
    created_at,
    total
)
SELECT
    g % 50000,
    CAST('2025-01-01 00:00:00+00' AS timestamptz) + g * CAST('30 seconds' AS interval),
    (g % 500) + 0.99
FROM GENERATE_SERIES(1, 1000000) AS g;

CREATE INDEX
    orders_customer_id
ON public.orders
    (customer_id);

CREATE INDEX
    orders_created_at
ON public.orders
    (created_at);

VACUUM ANALYZE public.orders;
```

The same query, sent through three drivers with different types of value for the parameter:

```sql
SELECT
    COUNT(*) AS orders
FROM public.orders AS o
WHERE o.customer_id = $1;
```

- psycopg 3.3: an `int` went as `smallint` and used the index, 4 buffers. A `Decimal` went as `numeric` and a `float` as `double precision`, and both scanned the table, 6,370 buffers. A `str` went without a type, and Postgres used the column's.
- pgjdbc 42.7: `setInt` and `setLong` used the index. `setBigDecimal` and `setDouble` scanned. `setString` failed with `operator does not exist: integer = character varying`.
- node-postgres 8.23: every parameter goes without a type, so Postgres used the column's each time. A number with a fraction failed instead of scanning.

Results were the same on **Postgres 19** and **18**. In a plan, look for a cast on the column's side of the filter:

```text
Filter: ((customer_id)::numeric = '4242'::numeric)
```

To check a query without the app, `EXPLAIN (GENERIC_PLAN)` (**Postgres 16** and later) plans it with the parameter types alone:

```sql
EXPLAIN (GENERIC_PLAN)
SELECT
    COUNT(*) AS orders
FROM public.orders AS o
WHERE o.customer_id = CAST($1 AS numeric);
```

That plan scans. With `CAST($1 AS integer)`, it uses the index.

The time zone problem in the backfire row needs no driver to see:

```sql
SET TIME ZONE 'UTC';

SELECT
    COUNT(*) AS orders
FROM public.orders AS o
WHERE o.created_at < CAST('2025-01-01 03:00:00' AS timestamp);

SET TIME ZONE 'America/New_York';

SELECT
    COUNT(*) AS orders
FROM public.orders AS o
WHERE o.created_at < CAST('2025-01-01 03:00:00' AS timestamp);
```

359 rows, then 959, and the plan was an index scan on `orders_created_at` both times, so the index doesn't save you from the wrong answer. Send `timestamptz` values for `timestamptz` columns: in psycopg, a `datetime` with `tzinfo` set.

```sql
DROP TABLE public.orders; /*If you're following along*/
```
