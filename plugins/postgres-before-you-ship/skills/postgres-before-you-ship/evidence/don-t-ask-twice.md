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

The `LASTVAL()` function can backfire once a trigger writes to another table, so insert one more order and ask for the last sequence value:

```sql
INSERT INTO
    public.orders_demo
(
    customer_id
)
VALUES
    (6);

SELECT
    LASTVAL() AS lastval_before_trigger; /*The order's id: 6*/
```

Now add an audit table whose identity starts at 1000, and a trigger that writes to it:

```sql
CREATE TABLE
    public.orders_audit
(
    audit_id integer GENERATED ALWAYS AS IDENTITY (START WITH 1000) PRIMARY KEY,
    order_id integer NOT NULL
);

CREATE FUNCTION
    public.orders_audit_fn()
RETURNS trigger
LANGUAGE plpgsql
AS
$$
BEGIN
    INSERT INTO
        public.orders_audit
    (
        order_id
    )
    VALUES
        (NEW.order_id);
    RETURN NEW;
END;
$$;

CREATE TRIGGER
    orders_audit_trg
AFTER INSERT
ON public.orders_demo
FOR EACH ROW
EXECUTE FUNCTION public.orders_audit_fn();

INSERT INTO
    public.orders_demo
(
    customer_id
)
VALUES
    (7)
RETURNING
    order_id; /*Still the order's id: 7*/

SELECT
    LASTVAL() AS lastval_after_trigger; /*1000, the audit row's id*/
```

The same `LASTVAL()` call that returned the order's id, 6, returned the audit row's id, 1000, once the trigger was on the table. `RETURNING` kept returning the order's id.

`CURRVAL()` takes the name of a sequence, so the trigger's insert doesn't change what it returns:

```sql
SELECT
    CURRVAL(PG_GET_SERIAL_SEQUENCE('public.orders_demo', 'order_id')) AS currval_after_trigger; /*7, the order's id*/
```

It returned 7, the order's id, on **Postgres 19** and **18**. It is still a second statement for a value `RETURNING` had already returned.

```sql
/*If you're following along*/
DROP TABLE public.orders_demo, public.orders_archive, public.orders_audit;

DROP FUNCTION public.orders_audit_fn();
```
