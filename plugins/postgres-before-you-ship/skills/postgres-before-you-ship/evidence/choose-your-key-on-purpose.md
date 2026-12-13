# Choose your key on purpose: evidence

The card: [Choose your key on purpose](../cards/choose-your-key-on-purpose.md)

The same million rows three times, with three primary keys:

```sql
CREATE TABLE
    public.key_demo
(
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    /*or: id uuid DEFAULT GEN_RANDOM_UUID() PRIMARY KEY*/
    /*or: id uuid DEFAULT UUIDV7() PRIMARY KEY*/
    customer_id integer NOT NULL,
    amount numeric(19, 2) NOT NULL,
    notes char(50) NOT NULL DEFAULT 'x'
);

/*Run 100 times*/
INSERT INTO
    public.key_demo
(
    customer_id,
    amount
)
SELECT
    g.i % 1000,
    g.i
FROM GENERATE_SERIES(1, 10000) AS g(i);

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.key_demo_pkey')) AS primary_key_size;
```

Run the INSERT 100 times, and then do the whole thing again for the other two keys, dropping the table in between. With `\timing` on, the 100 inserts took 2.1 to 2.3 seconds with the `bigint` identity, 2.7 to 2.9 seconds with `uuidv7()`, and 4.7 to 5 seconds with `gen_random_uuid()`. The primary keys came out at 21 MB, 30 MB, and 37 to 38 MB.

Now `integer` against `bigint`, the same million rows each:

```sql
CREATE TABLE
    public.key_int
(
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id integer NOT NULL,
    amount numeric(19, 2) NOT NULL,
    notes char(50) NOT NULL DEFAULT 'x'
);

CREATE TABLE
    public.key_big
(
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id integer NOT NULL,
    amount numeric(19, 2) NOT NULL,
    notes char(50) NOT NULL DEFAULT 'x'
);

INSERT INTO
    public.key_int
(
    customer_id,
    amount
)
SELECT
    g.i % 1000,
    g.i
FROM GENERATE_SERIES(1, 1000000) AS g(i);

INSERT INTO
    public.key_big
(
    customer_id,
    amount
)
SELECT
    g.i % 1000,
    g.i
FROM GENERATE_SERIES(1, 1000000) AS g(i);

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.key_int_pkey')) AS int_primary_key,
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.key_int')) AS int_table,
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.key_big_pkey')) AS bigint_primary_key,
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.key_big')) AS bigint_table;

SELECT
    PG_COLUMN_SIZE(1::bigint) AS bigint_bytes,
    PG_COLUMN_SIZE(GEN_RANDOM_UUID()) AS uuid_bytes;
```

The primary key was 21 MB on both, and the table was 96 MB on both. Index entries are padded to 8 bytes, so the four bytes `integer` saves never show up. A `bigint` value takes 8 bytes and a UUID takes 16 bytes, so a UUID key makes the index bigger, and every foreign key column that points at it.

The other cost of `integer` is its ceiling. An `integer` identity stops at 2,147,483,647, about 2.1 billion.

On **Postgres 19** and **18** alike, the random UUIDs also wrote the most WAL, 216 MB against 189 MB for `bigint` and 202 MB for `uuidv7()`, because inserts spread across the whole index touch more pages for the first time after each checkpoint, and each of those gets written to the WAL in full.

On **17** and earlier, there's no `uuidv7()` built in, so generate them in the application or use an extension.

```sql
DROP TABLE public.key_demo, public.key_int, public.key_big; /*If you're following along*/
```
