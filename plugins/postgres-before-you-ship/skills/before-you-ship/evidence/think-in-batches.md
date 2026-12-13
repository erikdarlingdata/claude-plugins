# Think in batches: evidence

The card: [Think in batches](../cards/think-in-batches.md)

A table to practice on, two million orders with `created` rising alongside `id`:

```sql
CREATE TABLE
    public.orders
(
    id integer PRIMARY KEY,
    customer_id integer NOT NULL,
    status smallint NOT NULL,
    created timestamp NOT NULL,
    notes char(100) NOT NULL
);

INSERT INTO
    public.orders
(
    id,
    customer_id,
    status,
    created,
    notes
)
SELECT
    g.i,
    CAST((CAST(g.i AS bigint) * 7919) % 100000 + 1 AS integer),
    1,
    CAST('2022-01-01' AS timestamp) + MAKE_INTERVAL(mins => g.i),
    'x'
FROM GENERATE_SERIES(1, 2000000) AS g(i);

VACUUM ANALYZE public.orders;
```

The batch loop walks the primary key. It finds where the next batch ends with `LIMIT`, updates up to that key, and commits:

```sql
CREATE OR REPLACE PROCEDURE
    public.close_old_orders(batch_size integer)
LANGUAGE plpgsql
AS
$$
DECLARE
    last_id integer := 0;
    next_max integer;
BEGIN
    LOOP
        SELECT
            MAX(x.id)
        INTO
            next_max
        FROM
        (
            SELECT
                o.id
            FROM public.orders AS o
            WHERE o.id > last_id
            AND   o.created < CAST('2023-11-01' AS timestamp)
            ORDER BY
                o.id
            LIMIT batch_size
        ) AS x;

        EXIT WHEN next_max IS NULL;

        UPDATE
            public.orders AS o
        SET
            status = 2
        WHERE o.id > last_id
        AND   o.id <= next_max
        AND   o.created < CAST('2023-11-01' AS timestamp);

        last_id := next_max;

        COMMIT;
    END LOOP;
END;
$$;

CALL public.close_old_orders(5000);
```

Run the `CALL` by itself, not inside `BEGIN`, and from a driver in autocommit mode. In psycopg, that's `autocommit=True` on the connection.

On **Postgres 19**, with a second session updating one row inside the range and one outside it every 50 ms, the single UPDATE took 4.3 to 4.7 seconds and made the in-range update wait 1.9 to 2 seconds. Batches took 5.8 to 6.2 seconds at 1,000 rows, 5.4 to 5.6 at 5,000, and 5.1 to 5.4 at 50,000, and neither update waited more than about 90 ms, on **Postgres 19** and **18** alike.

For loading from an application, `COPY` takes rows in a stream. With psycopg, into a load table of your own:

```sql
with conn.cursor() as cur:
    with cur.copy(
        "COPY public.vote_load (postid, votetypeid, creationdate) FROM STDIN"
    ) as copy:
        for row in rows:
            copy.write_row(row)
```

When `COPY` doesn't fit, one INSERT with arrays for parameters and `UNNEST` in the `SELECT` is the next best thing: one statement and one round trip for all the rows.

```sql
DROP PROCEDURE public.close_old_orders(integer); /*If you're following along*/

DROP TABLE public.orders;
```
