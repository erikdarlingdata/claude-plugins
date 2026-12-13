# Soft deletes are a filter on every query: evidence

The card: [Soft deletes are a filter on every query](../cards/soft-deletes-are-a-filter-on-every-query.md)

A million accounts, with 80% of them deleted (four out of five), and the pieces every soft-delete table needs from the start:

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
```

One month's active accounts, with no index on `created`, was a Parallel Seq Scan that read about 21,000 buffers:

```sql
EXPLAIN (ANALYZE, BUFFERS)
SELECT
    COUNT(*) AS accounts
FROM public.accounts_sd AS a
WHERE a.created >= CAST('2021-03-01' AS timestamp)
AND   a.created < CAST('2021-04-01' AS timestamp)
AND   NOT a.is_deleted;
```

With a plain index on `created` that kept every row, the same query read 360 buffers:

```sql
CREATE INDEX
    accounts_sd_created_all
ON public.accounts_sd
    (created);

/*Run the EXPLAIN again*/
```

It was an Index Scan with `Filter: (NOT is_deleted)`, visiting the table for every row of the month to throw four of five away. Now the same index limited to the active rows, a unique index for one active row per email, and a view with the filter written once:

```sql
DROP INDEX public.accounts_sd_created_all;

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

An Index Only Scan on `accounts_sd_created_active`, 2,976 accounts, 12 buffers, under 1 ms. The partial index was 4.4 MB against 21 MB for the one that kept every row:

```sql
SELECT
    PG_SIZE_PRETTY(PG_RELATION_SIZE('public.accounts_sd_created_active')) AS partial_index;
```

The spelling of the filter matters, because Postgres has to match it to the index's. These four queries ask for the same active accounts, and a fifth passes the flag as a parameter:

```sql
EXPLAIN
SELECT
    COUNT(*) AS accounts
FROM public.accounts_sd AS a
WHERE a.created >= CAST('2021-03-01' AS timestamp)
AND   a.created < CAST('2021-04-01' AS timestamp)
AND   a.is_deleted = false;

EXPLAIN
SELECT
    COUNT(*) AS accounts
FROM public.accounts_sd AS a
WHERE a.created >= CAST('2021-03-01' AS timestamp)
AND   a.created < CAST('2021-04-01' AS timestamp)
AND   a.is_deleted IS NOT TRUE;

EXPLAIN
SELECT
    COUNT(*) AS accounts
FROM public.accounts_sd AS a
WHERE a.created >= CAST('2021-03-01' AS timestamp)
AND   a.created < CAST('2021-04-01' AS timestamp)
AND   a.is_deleted IS FALSE;

EXPLAIN (GENERIC_PLAN)
SELECT
    COUNT(*) AS accounts
FROM public.accounts_sd AS a
WHERE a.created >= CAST('2021-03-01' AS timestamp)
AND   a.created < CAST('2021-04-01' AS timestamp)
AND   a.is_deleted = $1;
```

`is_deleted = false` used the partial index on both versions. `IS NOT TRUE` and `IS FALSE` used it on **Postgres 19**, which knows the column can't be NULL, and were a Parallel Seq Scan on **Postgres 18**. `is_deleted = $1` scanned the table under the generic plan on both, because the plan has to work for `true` too.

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
