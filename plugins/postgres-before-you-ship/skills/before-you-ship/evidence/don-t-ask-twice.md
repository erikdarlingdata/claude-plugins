# Don't ask twice: evidence

The card: [Don't ask twice](../cards/don-t-ask-twice.md)

Orders with an identity column:

```sql
CREATE TABLE
    public.orders_demo
(
    order_id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id integer NOT NULL,
    status text NOT NULL DEFAULT 'new'
);

CREATE TABLE
    public.orders_archive
(
    order_id integer PRIMARY KEY,
    customer_id integer NOT NULL,
    status text NOT NULL
);

/*Every new id, in one statement*/
INSERT INTO
    public.orders_demo
(
    customer_id
)
SELECT
    g.i
FROM GENERATE_SERIES(1, 5) AS g(i)
RETURNING
    order_id,
    customer_id;
```

Before and after, on **Postgres 18** and later:

```sql
UPDATE
    public.orders_demo
SET
    status = 'shipped'
WHERE order_id <= 2
RETURNING
    order_id,
    old.status AS was,
    new.status AS now;
```

Moving rows to the archive, with no window between the DELETE and the INSERT:

```sql
WITH
    moved AS
(
    DELETE FROM
        public.orders_demo
    WHERE status = 'shipped'
    RETURNING
        order_id,
        customer_id,
        status
)
INSERT INTO
    public.orders_archive
(
    order_id,
    customer_id,
    status
)
SELECT
    m.order_id,
    m.customer_id,
    m.status
FROM moved AS m;
```

The snapshot trap from the risk row:

```sql
WITH
    upd AS
(
    UPDATE
        public.orders_demo
    SET
        status = 'paid'
    WHERE order_id = 3
    RETURNING
        order_id
)
SELECT
    d.order_id,
    d.status
FROM public.orders_demo AS d
WHERE d.order_id = 3; /*Still says new*/
```

Run the SELECT again on its own afterward, and it says `paid`.

```sql
DROP TABLE public.orders_demo, public.orders_archive; /*If you're following along*/
```
