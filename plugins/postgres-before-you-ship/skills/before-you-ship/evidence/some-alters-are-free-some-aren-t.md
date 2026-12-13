# Some ALTERs are free. Some aren't.: evidence

The card: [Some ALTERs are free. Some aren't.](../cards/some-alters-are-free-some-aren-t.md)

To see whether an ALTER rewrote the table, compare its file number before and after:

```sql
CREATE TABLE
    public.alter_demo
(
    id integer PRIMARY KEY,
    amount numeric(19, 2) NOT NULL
);

INSERT INTO
    public.alter_demo
SELECT
    g.i,
    g.i
FROM GENERATE_SERIES(1, 1000000) AS g(i);

SELECT
    PG_RELATION_FILENODE('public.alter_demo') AS before_alter;

ALTER TABLE
    public.alter_demo
ADD COLUMN
    created timestamptz NOT NULL DEFAULT NOW();

SELECT
    PG_RELATION_FILENODE('public.alter_demo') AS after_alter; /*Same number*/

ALTER TABLE
    public.alter_demo
ADD COLUMN
    jitter double precision NOT NULL DEFAULT RANDOM();

SELECT
    PG_RELATION_FILENODE('public.alter_demo') AS after_random; /*New number: rewritten*/
```

Give the ALTER a short fuse, so it gives up instead of becoming the head of a blocking chain:

```sql
SET lock_timeout = '500ms';

ALTER TABLE
    public.alter_demo
ADD COLUMN
    c1 integer;

RESET lock_timeout;
```

With a reader holding the table, it failed after 500 ms with `canceling statement due to lock timeout`, and nothing waited behind it any longer than that. Retry in a loop with a pause between tries, until it lands between queries.

```sql
DROP TABLE public.alter_demo; /*If you're following along*/
```
