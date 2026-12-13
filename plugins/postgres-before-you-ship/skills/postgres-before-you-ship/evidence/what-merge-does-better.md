# What MERGE does better: evidence

The card: [What MERGE does better](../cards/what-merge-does-better.md)

The `RETURNING` upside matters most with inserts. Say you're copying rows into a table with an identity column and need to know which new id each old row got:

```sql
CREATE TABLE
    public.target
(
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL
);

CREATE TABLE
    public.staging
(
    old_id integer NOT NULL,
    name text NOT NULL
);

INSERT INTO
    public.staging
(
    old_id,
    name
)
VALUES
    (101, 'first'),
    (102, 'second'),
    (103, 'first');
```

An INSERT can't hand back `old_id`. `RETURNING s.old_id` fails with `missing FROM-clause entry for table "s"`. The MERGE can:

```sql
MERGE INTO
    public.target AS t
USING public.staging AS s
  ON FALSE
WHEN NOT MATCHED
THEN
    INSERT
    (
        name
    )
    VALUES
    (
        s.name
    )
RETURNING
    MERGE_ACTION() AS action,
    s.old_id,
    t.id AS new_id;
```

`ON FALSE` means nothing ever matches, so every source row is inserted, and each comes back with its old id and its new one: 101 got 1, 102 got 2, and 103 got 3, even though 101 and 103 have the same name. Joining back on `name` couldn't have told those two apart.

Duplicates in the source:

```sql
CREATE TABLE
    public.prices
(
    sku integer PRIMARY KEY,
    price numeric(10, 2) NOT NULL
);

CREATE TABLE
    public.price_feed
(
    sku integer NOT NULL,
    price numeric(10, 2) NOT NULL
);

INSERT INTO
    public.prices
(
    sku,
    price
)
VALUES
    (1, 10.00),
    (2, 20.00),
    (3, 30.00);

INSERT INTO
    public.price_feed
(
    sku,
    price
)
VALUES
    (1, 11.00),
    (1, 12.00),
    (2, 21.00);

/*Finishes, and sets sku 1 to one of the two prices*/
BEGIN;

UPDATE
    public.prices AS p
SET
    price = f.price
FROM public.price_feed AS f
WHERE f.sku = p.sku;

ROLLBACK;

/*Fails*/
MERGE INTO
    public.prices AS p
USING public.price_feed AS f
  ON f.sku = p.sku
WHEN MATCHED
THEN
    UPDATE
    SET
        price = f.price;
```

The UPDATE reported `UPDATE 2` and set sku 1 to 11.00, with nothing to say 12.00 was in the feed too. The MERGE failed with `HINT: Ensure that not more than one source row matches any one target row.` A `WHEN MATCHED AND` condition that skips one of them lets the duplicate through, so the guard only covers rows that would be acted on twice.

The next card drops these tables at the end.
