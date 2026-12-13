# The most dangerous ALTER: evidence

The card: [The most dangerous ALTER](../cards/the-most-dangerous-alter.md)

First, which ALTERs rewrite the table. A million-row table with a primary key and one more index, and a `varchar` widened from 20 to 50:

```sql
CREATE TABLE
    public.danger_types
(
    id integer PRIMARY KEY,
    code varchar(20) NOT NULL,
    notes char(100) NOT NULL DEFAULT 'x'
);

INSERT INTO
    public.danger_types
(
    id,
    code
)
SELECT
    g.i,
    'c' || g.i
FROM GENERATE_SERIES(1, 1000000) AS g(i);

CREATE INDEX
    danger_types_code
ON public.danger_types
    (code);

VACUUM ANALYZE public.danger_types;

SELECT
    PG_RELATION_FILENODE('public.danger_types') AS before_alter;

ALTER TABLE
    public.danger_types
ALTER COLUMN
    code TYPE varchar(50);

SELECT
    PG_RELATION_FILENODE('public.danger_types') AS after_varchar; /*Same number*/
```

With `\timing` on, the widening took 1.6 ms and the file number stayed the same. Now the `integer` to `bigint` change, with a second session sending a one-row SELECT a second after it starts:

```sql
/*Session 1*/
ALTER TABLE
    public.danger_types
ALTER COLUMN
    id TYPE bigint;

SELECT
    PG_RELATION_FILENODE('public.danger_types') AS after_bigint; /*New number: rewritten*/
```

```sql
/*Session 2*/
SELECT
    d.code
FROM public.danger_types AS d
WHERE d.id = 1;
```

The ALTER took 3.4 to 3.7 seconds and wrote a new file. The SELECT sat there until the ALTER finished, so for 3.4 to 3.7 seconds nothing could read the table, even though it only asked for one row.

The safe pattern, on a million-row table with an identity key and a child table pointing at it:

```sql
CREATE TABLE
    public.danger_demo
(
    id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    code varchar(20) NOT NULL,
    notes char(100) NOT NULL DEFAULT 'x'
);

INSERT INTO
    public.danger_demo
(
    code
)
SELECT
    'c' || g.i
FROM GENERATE_SERIES(1, 1000000) AS g(i);

CREATE TABLE
    public.danger_child
(
    id integer PRIMARY KEY,
    demo_id integer NOT NULL REFERENCES public.danger_demo (id)
);

INSERT INTO
    public.danger_child
(
    id,
    demo_id
)
SELECT
    g.i,
    g.i
FROM GENERATE_SERIES(1, 1000) AS g(i);

VACUUM ANALYZE public.danger_demo;
```

Then the steps:

```sql
/*1. The new column: catalog-only*/
ALTER TABLE
    public.danger_demo
ADD COLUMN
    id_new bigint;

/*2. Keep new and changed rows in sync*/
CREATE FUNCTION
    public.danger_sync()
RETURNS trigger
LANGUAGE plpgsql
AS
$$
BEGIN
    NEW.id_new := NEW.id;
    RETURN NEW;
END;
$$;

CREATE TRIGGER
    danger_sync
BEFORE INSERT OR UPDATE ON public.danger_demo
FOR EACH ROW
EXECUTE FUNCTION public.danger_sync();

/*3. Backfill, in batches in real life*/
UPDATE
    public.danger_demo
SET
    id_new = id
WHERE id_new IS NULL;

/*4. The future primary key's index, without blocking writes*/
CREATE UNIQUE INDEX CONCURRENTLY
    danger_demo_id_new
ON public.danger_demo
    (id_new);

/*5. NOT NULL without a long lock: the validated CHECK lets SET NOT NULL skip its scan*/
ALTER TABLE
    public.danger_demo
ADD CONSTRAINT
    id_new_not_null
CHECK (id_new IS NOT NULL)
NOT VALID;

ALTER TABLE
    public.danger_demo
VALIDATE CONSTRAINT
    id_new_not_null;

ALTER TABLE
    public.danger_demo
ALTER COLUMN
    id_new SET NOT NULL;

/*The CHECK has done its job*/
ALTER TABLE
    public.danger_demo
DROP CONSTRAINT
    id_new_not_null;
```

Then the swap, in one transaction:

```sql
BEGIN;

/*Give up instead of queueing behind a long transaction*/
SET LOCAL lock_timeout = '2s';

ALTER TABLE
    public.danger_child
DROP CONSTRAINT
    danger_child_demo_id_fkey;

ALTER TABLE
    public.danger_demo
DROP CONSTRAINT
    danger_demo_pkey;

/*Move the identity: the new column's sequence is bigint, and starts where the old one stopped*/
ALTER TABLE
    public.danger_demo
ALTER COLUMN
    id_new ADD GENERATED ALWAYS AS IDENTITY;

SELECT
    SETVAL
    (
        PG_GET_SERIAL_SEQUENCE('public.danger_demo', 'id_new'),
        NEXTVAL(PG_GET_SERIAL_SEQUENCE('public.danger_demo', 'id'))
    );

ALTER TABLE
    public.danger_demo
ALTER COLUMN
    id DROP IDENTITY;

ALTER TABLE
    public.danger_demo
RENAME COLUMN
    id TO id_old;

ALTER TABLE
    public.danger_demo
RENAME COLUMN
    id_new TO id;

ALTER TABLE
    public.danger_demo
ADD CONSTRAINT
    danger_demo_pkey
PRIMARY KEY USING INDEX
    danger_demo_id_new;

ALTER TABLE
    public.danger_child
ADD CONSTRAINT
    danger_child_demo_id_fkey
FOREIGN KEY (demo_id)
REFERENCES public.danger_demo (id)
NOT VALID;

DROP TRIGGER danger_sync ON public.danger_demo;

DROP FUNCTION public.danger_sync();

ALTER TABLE
    public.danger_demo
ALTER COLUMN
    id_old DROP NOT NULL;

COMMIT;

/*Checks the children without blocking writes*/
ALTER TABLE
    public.danger_child
VALIDATE CONSTRAINT
    danger_child_demo_id_fkey;

DROP TABLE public.danger_child, public.danger_demo, public.danger_types; /*If you're following along*/
```

On the million rows: the backfill took 6.3 seconds as one statement, the concurrent index build 0.8 seconds, the `VALIDATE` 0.13 seconds, and `SET NOT NULL` under 1 ms because the validated CHECK already proved it. Every statement in the swap took under 1 ms and the `COMMIT` took 28 ms, so the swap held its locks for under 30 ms. It still takes an `ACCESS EXCLUSIVE` lock on both tables, so it gets a `lock_timeout` and a retry the same way [the cheap ALTERs](../cards/some-alters-are-free-some-aren-t.md) do. On **Postgres 18** and later, `ADD CONSTRAINT ... NOT NULL id_new NOT VALID` followed by `VALIDATE` replaces the CHECK in step 5. Drop `id_old` later, once nothing reads it.

The identity has to move inside the swap. Left on the old column, the swap stops at `DROP NOT NULL` with `column "id_old" of relation "danger_demo" is an identity column` and rolls back. The three statements after the primary key is dropped give the new column its own identity, start its sequence where the old one stopped, and take the identity off the old column. The new sequence is `bigint` because the column is. After the swap, an insert that didn't supply `id` got the next value, and the sequence's maximum was 9,223,372,036,854,775,807.

A `serial` key has a default and a sequence instead of an identity, so move those inside the swap: `ALTER SEQUENCE ... AS bigint`, `SET DEFAULT` on the new column, `DROP DEFAULT` on the old one, and `ALTER SEQUENCE ... OWNED BY` the new column. Without the default, the next insert that doesn't supply `id` fails with a NULL in the new primary key. Without `AS bigint`, the sequence still stops at 2,147,483,647, and the change bought nothing.

`danger_child.demo_id` is still `integer`. Every column that references the key needs the same pattern before the parent's ids pass the `integer` limit.
