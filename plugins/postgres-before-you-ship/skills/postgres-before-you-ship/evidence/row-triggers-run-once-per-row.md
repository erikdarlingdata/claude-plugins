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

With no trigger on the table, updating every row:

```sql
UPDATE
    public.accounts
SET
    balance = balance + 1;
```

With `\timing` on, that took 0.74 to 0.82 seconds for the 200,000 rows.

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

UPDATE
    public.accounts
SET
    balance = balance + 1;
```

The same update with the row trigger in place took 1.59 to 1.80 seconds, and wrote 200,000 audit rows, one per call of the function. In the fresh-table runs the audit table held 200,000 rows each way.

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

With the statement trigger, the update took 1.11 to 1.25 seconds and wrote the same 200,000 audit rows. Each timing came from a fresh copy of the table, three runs each, with a `CHECKPOINT` before the update, on **Postgres 19** and **18**. The `WHERE` in the statement version also keeps rows that didn't really change out of the audit, and an empty transition table makes its INSERT insert nothing.

```sql
DROP TABLE public.accounts, public.accounts_audit;

DROP FUNCTION
    public.audit_row(),
    public.audit_statement(); /*If you're following along*/
```
