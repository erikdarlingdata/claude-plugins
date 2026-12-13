# MERGE's fine print: evidence

The card: [MERGE's fine print](../cards/merge-s-fine-print.md)

The partial feed, using the prices from the previous card, with the duplicate gone and sku 1 missing:

```sql
DELETE FROM
    public.price_feed
WHERE sku = 1;

BEGIN;

MERGE INTO
    public.prices AS p
USING public.price_feed AS f
  ON f.sku = p.sku
WHEN MATCHED
THEN
    UPDATE
    SET
        price = f.price
WHEN NOT MATCHED BY SOURCE
THEN
    DELETE
RETURNING
    MERGE_ACTION() AS action,
    p.sku;

ROLLBACK;
```

Three rows came back: `UPDATE` for sku 2, and `DELETE` for 1 and 3.

The plan cost, on the Stack Overflow 2010 users:

```sql
EXPLAIN
MERGE INTO
    public.users AS u
USING
(
    VALUES
        (22656, 1)
) AS s(id, bump)
  ON u.id = s.id
WHEN MATCHED
THEN
    UPDATE
    SET
        views = u.views + s.bump;

EXPLAIN
MERGE INTO
    public.users AS u
USING
(
    VALUES
        (22656, 1)
) AS s(id, bump)
  ON u.id = s.id
WHEN MATCHED
THEN
    UPDATE
    SET
        views = u.views + s.bump
WHEN NOT MATCHED BY SOURCE
AND u.lastaccessdate < CAST('2000-01-01' AS timestamp)
THEN
    DELETE;
```

The first is an Index Scan on `pk_users__id`. The second is a Nested Loop Left Join over a Seq Scan of all the users, even though its extra condition matches none of them: `Tuples: updated=1 skipped=298610` under `EXPLAIN (ANALYZE)`, inside a transaction you roll back.

The race is the same one the upsert card ran: four sessions, the same new key at the same moment. `MERGE` with `WHEN NOT MATCHED THEN INSERT` raised unique violations on about 60% of the calls.

```sql
DROP TABLE public.target, public.staging, public.prices, public.price_feed; /*If you're following along*/
```
