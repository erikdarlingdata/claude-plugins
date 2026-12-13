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

Then the counts, one process at a time and with enough memory that nothing spills, so the type is the only difference:

```sql
SET max_parallel_workers_per_gather = 0;

SET work_mem = '256MB';

SELECT
    COUNT(DISTINCT td.owner_int) AS owners
FROM public.type_demo AS td;

/*Swap in owner_num, owner_text, key_uuid, and key_text*/
```

The text columns pay for the collation, here `en_US.utf8`. Counting `key_text COLLATE "C"`, which compares bytes, took 1.6 seconds instead of 8.7, but it sorts differently from what users expect, so it's a choice for keys, not for names.

Each value's size, from `pg_column_size()`: 4 bytes as `integer`, 7 as `numeric`, 6 as text, 16 as `uuid`, and 37 as a UUID in text.

And the sorting trap, in one line:

```sql
SELECT
    CAST('2010-10-01' AS text) < CAST('2010-9-30' AS text) AS text_says,
    CAST('2010-10-01' AS date) < CAST('2010-9-30' AS date) AS date_says;
```

Text says October comes first. The date says it doesn't.

```sql
DROP TABLE public.type_demo; /*If you're following along*/
```
