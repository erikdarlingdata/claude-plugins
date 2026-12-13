# The write tax: evidence

The card: [The write tax](../cards/the-write-tax.md)

A table with an index for the `UPDATE` to find its rows, one more index, and a fillfactor that leaves room on each page for new row versions:

```sql
CREATE TABLE
    public.write_tax_users
(
    id integer NOT NULL
        PRIMARY KEY,
    reputation integer NOT NULL,
    last_access_date timestamptz NOT NULL,
    display_name text NOT NULL
)
WITH
    (fillfactor = 90);

INSERT INTO
    public.write_tax_users
(
    id,
    reputation,
    last_access_date,
    display_name
)
SELECT
    g.i,
    g.i % 1000,
    CAST('2025-01-01 00:00:00+00' AS timestamptz) + g.i * CAST('1 minute' AS interval),
    'user ' || g.i
FROM GENERATE_SERIES(1, 1000000) AS g(i);

/*The index the UPDATE uses to find its rows*/
CREATE INDEX
    write_tax_reputation
ON public.write_tax_users
    (reputation);

CREATE INDEX
    write_tax_display_name
ON public.write_tax_users
    (display_name);

VACUUM ANALYZE public.write_tax_users;
```

Update 10,000 rows, the way an app records a login:

```sql
EXPLAIN (ANALYZE, BUFFERS, WAL)
UPDATE
    public.write_tax_users AS u
SET
    last_access_date = NOW()
WHERE u.reputation IN (191, 192, 193, 194, 195, 196, 197, 198, 199, 200);
```

Then check how many updates were HOT:

```sql
SELECT
    st.n_tup_upd,
    st.n_tup_hot_upd,
    st.n_tup_newpage_upd
FROM pg_stat_user_tables AS st
WHERE st.schemaname = 'public'
AND   st.relname = 'write_tax_users';
```

All 10,000 were. The update wrote 10,000 WAL records, 0.78 MB, and touched 22,164 buffers. No index changed.

Drop the table, run the first block again to rebuild it, add one index for a report somebody might run, and run the same update:

```sql
CREATE INDEX
    write_tax_last_access_date
ON public.write_tax_users
    (last_access_date);

EXPLAIN (ANALYZE, BUFFERS, WAL)
UPDATE
    public.write_tax_users AS u
SET
    last_access_date = NOW()
WHERE u.reputation IN (191, 192, 193, 194, 195, 196, 197, 198, 199, 200);
```

None of the 10,000 updates were HOT. The update wrote 50,424 WAL records, 3.5 MB, and touched 132,884 buffers. That's about one heap record per row, plus one new entry per row in each of the four indexes, including the primary key and `write_tax_display_name`, whose columns didn't change. 10,000 updates across four indexes is 40,000 index entries, and with the 10,000 heap records that accounts for 50,000 of the 50,424 records.

The new entries grew `write_tax_reputation` from 896 pages to 917, and `pg_stat_user_indexes` showed `idx_scan` at 0 for the new index the whole time. Results were the same on **Postgres 19** and **18**.

Room on the page matters as much as the indexed column. `n_tup_newpage_upd` (**Postgres 16** and later) counts updates whose new row version went to another page. On the same table at the default fillfactor of 100, none of the 10,000 updates were HOT: `n_tup_newpage_upd` counted all 10,000, because freshly loaded pages had no room.

```sql
DROP TABLE public.write_tax_users; /*If you're following along*/
```
