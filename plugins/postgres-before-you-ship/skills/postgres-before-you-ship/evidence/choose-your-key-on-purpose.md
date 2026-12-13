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

On **Postgres 19** and **18** alike, the random UUIDs also wrote the most WAL, 216 MB against 189 MB for `bigint` and 202 MB for `uuidv7()`, because inserts spread across the whole index touch more pages for the first time after each checkpoint, and each of those gets written to the WAL in full.

On **17** and earlier, there's no `uuidv7()` built in, so generate them in the application or use an extension.

```sql
DROP TABLE public.key_demo; /*If you're following along*/
```
