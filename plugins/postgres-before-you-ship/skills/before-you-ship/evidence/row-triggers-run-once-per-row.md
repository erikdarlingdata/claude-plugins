# Row triggers run once per row: evidence

The card: [Row triggers run once per row](../cards/row-triggers-run-once-per-row.md)

Accounts and an audit table:

```sql
CREATE TABLE
    public.accounts
(
    id integer PRIMARY KEY,
    balance numeric(19, 2) NOT NULL,
    filler char(100) NOT NULL DEFAULT 'x'
);

CREATE TABLE
    public.accounts_audit
(
    account_id integer NOT NULL,
    old_balance numeric(19, 2),
    new_balance numeric(19, 2),
    changed_at timestamptz NOT NULL DEFAULT NOW()
);

INSERT INTO
    public.accounts
(
    id,
    balance
)
SELECT
    g.i,
    100
FROM GENERATE_SERIES(1, 200000) AS g(i);
```

The row-at-a-time version:

```sql
CREATE OR REPLACE FUNCTION
    public.audit_row()
RETURNS trigger
LANGUAGE plpgsql
AS
$$
BEGIN
    INSERT INTO
        public.accounts_audit
    (
        account_id,
        old_balance,
        new_balance
    )
    VALUES
    (
        NEW.id,
        OLD.balance,
        NEW.balance
    );

    RETURN NULL;
END;
$$;

CREATE TRIGGER
    accounts_audit_row
AFTER UPDATE ON public.accounts
FOR EACH ROW
EXECUTE FUNCTION public.audit_row();
```

The set-based version, with transition tables:

```sql
CREATE OR REPLACE FUNCTION
    public.audit_statement()
RETURNS trigger
LANGUAGE plpgsql
AS
$$
BEGIN
    INSERT INTO
        public.accounts_audit
    (
        account_id,
        old_balance,
        new_balance
    )
    SELECT
        n.id,
        o.balance,
        n.balance
    FROM new_rows AS n
    JOIN old_rows AS o
      ON o.id = n.id
    WHERE o.balance IS DISTINCT FROM n.balance;

    RETURN NULL;
END;
$$;

DROP TRIGGER accounts_audit_row ON public.accounts;

CREATE TRIGGER
    accounts_audit_statement
AFTER UPDATE ON public.accounts
REFERENCING
    OLD TABLE AS old_rows
    NEW TABLE AS new_rows
FOR EACH STATEMENT
EXECUTE FUNCTION public.audit_statement();

UPDATE
    public.accounts
SET
    balance = balance + 1;
```

The timings in the speed row came from a fresh copy of the table for each version, three runs each, on **Postgres 19** and **18**. The `WHERE` in the statement version also keeps rows that didn't really change out of the audit, and an empty transition table makes its INSERT insert nothing.

```sql
DROP TABLE public.accounts, public.accounts_audit;

DROP FUNCTION
    public.audit_row(),
    public.audit_statement(); /*If you're following along*/
```
