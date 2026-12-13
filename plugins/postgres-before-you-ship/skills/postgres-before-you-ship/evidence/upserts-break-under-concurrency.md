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

The race itself came from four Python threads, each with its own autocommit connection, all upserting the same new email at the same moment, 500 emails in a row, so 2,000 calls. Each of the four sessions ran the same transaction for every email. Check first looked for the row and then updated it or inserted it:

```sql
/*Sessions 1 to 4, the same in each*/
DO
$$
BEGIN
    IF EXISTS
    (
        SELECT
            1
        FROM public.account_details AS ad
        WHERE ad.email = 'user1@example.com'
    )
    THEN
        UPDATE
            public.account_details
        SET
            etc = 'session'
        WHERE email = 'user1@example.com';
    ELSE
        INSERT INTO
            public.account_details
        (
            email,
            etc
        )
        VALUES
            ('user1@example.com', 'session');
    END IF;
END;
$$;
```

Update first ran the `UPDATE`, then inserted if it found no row. `MERGE` and `ON CONFLICT` were each one statement:

```sql
/*Sessions 1 to 4, the same in each*/
MERGE INTO public.account_details AS ad
USING
(
    SELECT
        CAST('user2@example.com' AS text) AS email,
        CAST('session' AS text) AS etc
) AS s
ON ad.email = s.email
WHEN MATCHED
THEN
    UPDATE SET
        etc = s.etc
WHEN NOT MATCHED
THEN
    INSERT
    (
        email,
        etc
    )
    VALUES
    (
        s.email,
        s.etc
    );

INSERT INTO
    public.account_details
(
    email,
    etc
)
VALUES
    ('user3@example.com', 'session')
ON CONFLICT (email)
DO UPDATE
SET
    etc = EXCLUDED.etc;
```

With each session waiting for the same start time before every email, checking first or updating first got 1,410 to 1,460 unique violations out of 2,000 calls, `MERGE` got 1,210 to 1,250, and `ON CONFLICT` got none. Every version ended with 500 rows, and only `ON CONFLICT` got there without errors. Checking first at `SERIALIZABLE` got 1,439 serialization failures on **Postgres 19** and 1,428 on **Postgres 18**.

The `REPEATABLE READ` run used the same `ON CONFLICT` statement inside a transaction started with:

```sql
/*Sessions 1 to 4, the same in each*/
BEGIN ISOLATION LEVEL REPEATABLE READ;

INSERT INTO
    public.account_details
(
    email,
    etc
)
VALUES
    ('user4@example.com', 'session')
ON CONFLICT (email)
DO UPDATE
SET
    etc = EXCLUDED.etc;

COMMIT;
```

It failed 1,230 to 1,330 of the 2,000 calls with `could not serialize access due to concurrent update`. The counts move with the machine. In a second set of runs, every version except plain `ON CONFLICT` failed 1,350 to 1,475 of the 2,000 calls, and plain `ON CONFLICT` still failed none.

The identity gap, on its own table. One row goes in, then 1,002 upserts hit it, and the next new row gets id 1004:

```sql
CREATE TABLE
    public.identity_gaps
(
    id integer GENERATED ALWAYS AS IDENTITY,
    email text PRIMARY KEY
);

INSERT INTO
    public.identity_gaps
(
    email
)
VALUES
    ('first@example.com');

DO
$$
BEGIN
    FOR i IN 1..1002
    LOOP
        INSERT INTO
            public.identity_gaps
        (
            email
        )
        VALUES
            ('first@example.com')
        ON CONFLICT (email)
        DO NOTHING;
    END LOOP;
END;
$$;

INSERT INTO
    public.identity_gaps
(
    email
)
VALUES
    ('second@example.com')
RETURNING
    id;
```

```sql
DROP TABLE public.account_details, public.identity_gaps; /*If you're following along*/
```
