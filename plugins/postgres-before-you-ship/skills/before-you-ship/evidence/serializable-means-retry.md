# SERIALIZABLE means retry: evidence

The card: [SERIALIZABLE means retry](../cards/serializable-means-retry.md)

Two doctors, and a rule that one stays on call:

```sql
CREATE TABLE
    public.doctors
(
    name text PRIMARY KEY,
    on_call boolean NOT NULL
);

INSERT INTO
    public.doctors
(
    name,
    on_call
)
VALUES
    ('alice', TRUE),
    ('bob', TRUE);
```

In two sessions, at the same time, each doctor runs:

```sql
BEGIN ISOLATION LEVEL SERIALIZABLE;

SELECT
    COUNT(*) AS on_call
FROM public.doctors AS d
WHERE d.on_call; /*2, so it's safe to go*/

UPDATE
    public.doctors
SET
    on_call = FALSE
WHERE name = 'alice'; /*bob in the other session*/

COMMIT;
```

The first to commit succeeds, and the other fails with SQLSTATE `40001`, at its UPDATE or its COMMIT depending on timing. Run the same thing with `REPEATABLE READ`, and both commit, leaving nobody on call. **Postgres 19** and **18** behaved the same.

The locking version, at the default isolation level:

```sql
BEGIN;

SELECT
    d.name
FROM public.doctors AS d
WHERE d.on_call
FOR UPDATE; /*The second session waits here*/

/*Update only if two rows came back*/

COMMIT;
```

```sql
DROP TABLE public.doctors; /*If you're following along*/
```
