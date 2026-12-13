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

With `\timing` on, the `NOW()` default took about 1 ms on a million rows. The `RANDOM()` default took 1.3 to 1.4 seconds, and that's the rewrite.

Now the lock queue. Session 1 reads the table and holds its transaction open:

```sql
/*Session 1*/
BEGIN;

SELECT
    COUNT(*)
FROM public.alter_demo AS a;

/*Leave it open for about four seconds, then COMMIT*/
```

With `\timing` on in sessions 2 and 3, session 2 starts a catalog-only ALTER while session 1 is still open:

```sql
/*Session 2*/
ALTER TABLE
    public.alter_demo
ADD COLUMN
    c1 integer;
```

Session 3 sends a one-row SELECT a second later:

```sql
/*Session 3*/
SELECT
    a.amount
FROM public.alter_demo AS a
WHERE a.id = 1;
```

The ALTER waited 3.5 seconds for session 1 to finish, then ran in about 1 ms. The SELECT waited 3 seconds, behind the ALTER, even though it only needed one row and session 1 was just a reader.

Give the ALTER a short fuse, so it gives up instead of becoming the head of a blocking chain. Run the same three sessions again, with the reader open, and this in session 2:

```sql
/*Session 2*/
SET lock_timeout = '500ms';

ALTER TABLE
    public.alter_demo
ADD COLUMN
    c2 integer;

RESET lock_timeout;
```

The ALTER failed after 500 ms with `canceling statement due to lock timeout`, and the SELECT in session 3 came back in about a millisecond. Nothing waited behind it any longer than that. Retry in a loop with a pause between tries, until it lands between queries.

```sql
DROP TABLE public.alter_demo; /*If you're following along*/
```
