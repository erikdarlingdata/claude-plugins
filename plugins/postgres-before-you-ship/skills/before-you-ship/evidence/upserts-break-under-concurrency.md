# Upserts break under concurrency: evidence

The card: [Upserts break under concurrency](../cards/upserts-break-under-concurrency.md)

A table keyed by email:

```sql
CREATE TABLE
    public.account_details
(
    id integer GENERATED ALWAYS AS IDENTITY,
    email text PRIMARY KEY,
    etc text
);
```

The upsert, as one statement with no race in it:

```sql
INSERT INTO
    public.account_details
(
    email,
    etc
)
VALUES
    ('a@example.com', 'first')
ON CONFLICT (email)
DO UPDATE
SET
    etc = EXCLUDED.etc;
```

`EXCLUDED` is the row that tried to go in. Add `WHERE account_details.etc IS DISTINCT FROM EXCLUDED.etc` after the `SET` to skip the write when nothing changed.

Get-or-create, on **Postgres 19**:

```sql
INSERT INTO
    public.account_details
(
    email,
    etc
)
VALUES
    ('a@example.com', 'second')
ON CONFLICT (email)
DO SELECT
RETURNING
    id,
    etc;
```

It returned the existing row, id 1 with `etc` still `first`, and left it alone. **Postgres 18** rejects `DO SELECT` as a syntax error, and the version that works there is a no-op update:

```sql
INSERT INTO
    public.account_details
(
    email,
    etc
)
VALUES
    ('a@example.com', 'second')
ON CONFLICT (email)
DO UPDATE
SET
    email = EXCLUDED.email
RETURNING
    id,
    etc;
```

The race itself came from four Python threads, each with its own autocommit connection, all upserting the same new email at the same moment, 500 emails in a row. Each check-first call ran a SELECT, then an UPDATE or INSERT, inside one transaction. Every version ended with 500 rows, and only `ON CONFLICT` got there without errors.

```sql
DROP TABLE public.account_details; /*If you're following along*/
```
