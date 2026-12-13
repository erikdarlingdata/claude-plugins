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

CHECKPOINT;
```

The job is to close every order created before November 2023. That's 963,359 of the two million:

```sql
SELECT
    COUNT(*) AS old_orders
FROM public.orders AS o
WHERE o.created < CAST('2023-11-01' AS timestamp);
```

As one statement, with the WAL position and the table size checked before and after, and `\timing` on:

```sql
SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.orders')) AS size_before,
    PG_CURRENT_WAL_LSN() AS start_lsn \gset

UPDATE
    public.orders AS o
SET
    status = 2
WHERE o.created < CAST('2023-11-01' AS timestamp);

SELECT
    PG_SIZE_PRETTY(PG_WAL_LSN_DIFF(PG_CURRENT_WAL_LSN(), :'start_lsn')) AS wal_written,
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.orders')) AS size_after;
```

The table grew from 300 MB to 445 MB, and the UPDATE wrote about 470 MB of WAL, because every updated row got a new version. The batch loop walks the primary key. It finds where the next batch ends with `LIMIT`, updates up to that key, and commits:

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

After dropping the table and building it again, the same size and WAL checks around the `CALL` showed the table going from 300 MB to 445 MB and about 470 MB of WAL. Batching didn't make the work smaller.

On **Postgres 19**, with a second session updating one row inside the range and one outside it every 50 ms, the single UPDATE took 4.3 to 4.7 seconds and made the in-range update wait 1.9 to 2 seconds. Batches took 5.8 to 6.2 seconds at 1,000 rows, 5.4 to 5.6 at 5,000, and 5.1 to 5.4 at 50,000, and neither update waited more than about 90 ms, on **Postgres 19** and **18** alike.

The row-by-row version commits after every one of the 963,359 rows:

```sql
CREATE OR REPLACE PROCEDURE
    public.close_old_orders_by_row()
LANGUAGE plpgsql
AS
$$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT
            o.id
        FROM public.orders AS o
        WHERE o.created < CAST('2023-11-01' AS timestamp)
        ORDER BY
            o.id
    LOOP
        UPDATE
            public.orders AS o
        SET
            status = 2
        WHERE o.id = r.id;

        COMMIT;
    END LOOP;
END;
$$;

CALL public.close_old_orders_by_row();
```

On a fresh copy of the table, it took 73 to 82 seconds, even though it never left the server.

For loading from an application, there's a table to load into, and 20,000 rows to send:

```sql
CREATE TABLE
    public.vote_load
(
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    postid integer NOT NULL,
    votetypeid smallint NOT NULL,
    creationdate timestamptz NOT NULL
);
```

With psycopg, on a connection in autocommit mode, these are the four ways other than `COPY`. The table was emptied between them:

```python
rows = [(i % 1000 + 1, 2, datetime(2010, 1, 1, tzinfo=timezone.utc)) for i in range(20000)]
sql = "INSERT INTO public.vote_load (postid, votetypeid, creationdate) VALUES (%s, %s, %s)"

# One INSERT per row, each autocommitted
for r in rows:
    conn.execute(sql, r)

# One INSERT per row, in one transaction
with conn.transaction():
    for r in rows:
        conn.execute(sql, r)

# executemany, in one transaction
with conn.transaction():
    with conn.cursor() as cur:
        cur.executemany(sql, rows)

# One INSERT from arrays
cols = list(zip(*rows))
conn.execute(
    "INSERT INTO public.vote_load (postid, votetypeid, creationdate) "
    "SELECT * FROM UNNEST(%s::integer[], %s::smallint[], %s::timestamptz[])",
    (list(cols[0]), list(cols[1]), list(cols[2])))
```

Those took 2.7 to 3.7 seconds, 1.6 to 2.1 seconds, 200 to 260 ms and 120 to 160 ms. `COPY` takes rows in a stream, and took 38 to 46 ms for the same 20,000. With psycopg, into the same table:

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

DROP PROCEDURE public.close_old_orders_by_row();

DROP TABLE public.orders;

DROP TABLE public.vote_load;
```
