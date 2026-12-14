# Types are a performance feature: evidence

The card: [Types are a performance feature](../cards/types-are-a-performance-feature.md)

On the Stack Overflow 2010 database. The same values in five columns:

```sql
CREATE TABLE
    public.type_demo
AS
SELECT
    p.id,
    p.owneruserid AS owner_int,
    CAST(p.owneruserid AS numeric) AS owner_num,
    CAST(p.owneruserid AS text) AS owner_text,
    GEN_RANDOM_UUID() AS key_uuid
FROM public.posts AS p
WHERE p.owneruserid IS NOT NULL;

ALTER TABLE
    public.type_demo
ADD COLUMN
    key_text text;

UPDATE
    public.type_demo
SET
    key_text = CAST(key_uuid AS text);

VACUUM ANALYZE public.type_demo;
```

The table held 3.57 million posts with an owner, 259,490 of them distinct. Then the counts, with `\timing` on, one process at a time and with enough memory that nothing spills, so the type is the only difference:

```sql
SET max_parallel_workers_per_gather = 0;

SET work_mem = '256MB';

SELECT
    COUNT(DISTINCT td.owner_int) AS owners
FROM public.type_demo AS td;

/*Swap in owner_num, owner_text, key_uuid, and key_text*/
```

Counting the distinct owners with no index to help took 0.63 to 1 second as `integer`, 1.8 to 2 seconds as `numeric`, and 5.2 to 6.2 seconds as `text`. Counting the random UUIDs took 1.2 to 1.6 seconds as `uuid` and 8.7 to 10 seconds stored as text.

The text columns pay for the collation, here `en_US.utf8`. Counting `key_text COLLATE "C"`, which compares bytes, took 1.6 seconds instead of 8.7, but it sorts differently from what users expect, so it's a choice for keys, not for names.

Each value's size, from `pg_column_size()`: 4 bytes as `integer`, 7 as `numeric`, 6 as text, 16 as `uuid`, and 37 as a UUID in text.

The indexes on the two key columns:

```sql
CREATE INDEX
    type_demo_uuid
ON public.type_demo
    (key_uuid);

CREATE INDEX
    type_demo_text
ON public.type_demo
    (key_text);

SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.type_demo_uuid')) AS uuid_index,
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.type_demo_text')) AS text_index;
```

The index was 107 MB as `uuid` and 201 MB as text.

And the sorting trap, in one line:

```sql
SELECT
    CAST('2010-10-01' AS text) < CAST('2010-9-30' AS text) AS text_says,
    CAST('2010-10-01' AS date) < CAST('2010-9-30' AS date) AS date_says;
```

Text says October comes first. The date says it doesn't. Ids stored as text sort the same way:

```sql
SELECT
    CAST(100 AS text) < CAST(9 AS text) AS text_says,
    100 < 9 AS integer_says;
```

Text says 100 comes before 9. The integer comparison says it doesn't.

Going too narrow has its own limit. An `integer` identity stops at 2,147,483,647, and adding one to that value fails:

```sql
SELECT
    CAST(2147483647 AS integer) + 1;
```

That returned `ERROR:  integer out of range`.

```sql
DROP TABLE public.type_demo; /*If you're following along*/
```
