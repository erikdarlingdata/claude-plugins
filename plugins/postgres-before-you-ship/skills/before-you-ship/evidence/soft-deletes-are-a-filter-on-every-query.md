# Soft deletes are a filter on every query: evidence

The card: [Soft deletes are a filter on every query](../cards/soft-deletes-are-a-filter-on-every-query.md)

A million accounts, four out of five of them deleted, with the pieces every soft-delete table needs from the start:

```sql
CREATE TABLE
    public.accounts_sd
(
    id integer PRIMARY KEY,
    email text NOT NULL,
    created timestamp NOT NULL,
    is_deleted boolean NOT NULL DEFAULT false,
    filler char(100) NOT NULL DEFAULT 'x'
);

INSERT INTO
    public.accounts_sd
(
    id,
    email,
    created,
    is_deleted
)
SELECT
    g.i,
    'user' || g.i || '@example.com',
    CAST('2020-01-01' AS timestamp) + MAKE_INTERVAL(mins => g.i * 3),
    g.i % 5 <> 0
FROM GENERATE_SERIES(1, 1000000) AS g(i);

VACUUM ANALYZE public.accounts_sd;

/*One active row per email*/
CREATE UNIQUE INDEX
    accounts_sd_email_active
ON public.accounts_sd
    (email)
WHERE NOT is_deleted;

/*The active rows, by date*/
CREATE INDEX
    accounts_sd_created_active
ON public.accounts_sd
    (created)
WHERE NOT is_deleted;

/*The filter, written once*/
CREATE VIEW
    public.active_accounts
AS
SELECT
    a.id,
    a.email,
    a.created
FROM public.accounts_sd AS a
WHERE NOT a.is_deleted;
```

Then the month:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS accounts
FROM public.active_accounts AS a
WHERE a.created >= CAST('2021-03-01' AS timestamp)
AND   a.created < CAST('2021-04-01' AS timestamp);
```

An Index Only Scan on `accounts_sd_created_active`, 2,976 accounts, 12 buffers, under 1 ms. With a plain index on `created` instead, it was an Index Scan with `Filter: (NOT is_deleted)`, visiting the table for every row of the month to throw four of five away.

And the uniqueness rule, with user1 soft-deleted and user5 active:

```sql
/*Works: the old row is deleted*/
INSERT INTO
    public.accounts_sd
(
    id,
    email,
    created
)
VALUES
    (1000001, 'user1@example.com', NOW());

/*Fails: duplicate key*/
INSERT INTO
    public.accounts_sd
(
    id,
    email,
    created
)
VALUES
    (1000002, 'user5@example.com', NOW());
```

```sql
DROP VIEW public.active_accounts;

DROP TABLE public.accounts_sd; /*If you're following along*/
```
