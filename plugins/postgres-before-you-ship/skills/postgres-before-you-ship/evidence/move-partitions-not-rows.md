# Move partitions, not rows: evidence

The card: [Move partitions, not rows](../cards/move-partitions-not-rows.md)

On the Stack Overflow 2010 database, the votes by year:

```sql
CREATE TABLE
    public.votes_part
(
    id integer NOT NULL,
    postid integer,
    votetypeid smallint,
    userid integer,
    creationdate timestamp NOT NULL,
    bountyamount integer,
    PRIMARY KEY (id, creationdate)
)
PARTITION BY RANGE (creationdate);

CREATE TABLE
    public.votes_2008
PARTITION OF public.votes_part
FOR VALUES FROM ('2008-01-01') TO ('2009-01-01');

CREATE TABLE
    public.votes_2009
PARTITION OF public.votes_part
FOR VALUES FROM ('2009-01-01') TO ('2010-01-01');

CREATE TABLE
    public.votes_2010
PARTITION OF public.votes_part
FOR VALUES FROM ('2010-01-01') TO ('2011-01-01');

/*Created ahead of time, and empty*/
CREATE TABLE
    public.votes_2011
PARTITION OF public.votes_part
FOR VALUES FROM ('2011-01-01') TO ('2012-01-01');

INSERT INTO
    public.votes_part
SELECT
    v.*
FROM public.votes AS v;

VACUUM ANALYZE public.votes_part;
```

Retiring 2008, which holds 884,821 votes:

```sql
ALTER TABLE
    public.votes_part
DETACH PARTITION
    public.votes_2008
CONCURRENTLY;
```

That took 4 to 9 ms and wrote 74 to 82 kB of WAL. Now `public.votes_2008` is a plain table to archive or drop. The same rows the hard way, on the original table, inside a transaction you roll back:

```sql
BEGIN;

DELETE FROM
    public.votes
WHERE creationdate < CAST('2009-01-01' AS timestamp);

ROLLBACK;

VACUUM (ANALYZE) public.votes;
```

The delete took 0.8 to 0.9 seconds and wrote 92 MB of WAL. Rolled back, the rows were left as dead rows for vacuum. In the test, the WAL was the difference between the WAL position before and after each statement, with a `CHECKPOINT` right before it. The first change to a page after a checkpoint is logged in full, and without the checkpoint both figures came out at half or less.

Pruning, in plain `EXPLAIN`: a filter on one month of `creationdate` scanned only `votes_2010`. A filter on `postid` alone got a Parallel Append over every remaining partition.

Now the lock queue. Put 2008 back, then start a transaction that reads the partitioned table and stays open for 4 seconds:

```sql
ALTER TABLE
    public.votes_part
ATTACH PARTITION
    public.votes_2008
FOR VALUES FROM ('2008-01-01') TO ('2009-01-01');
```

```sql
/*Session 1*/
BEGIN;

SELECT
    COUNT(*) AS votes
FROM public.votes_part AS v
WHERE v.postid = 4;

SELECT pg_sleep(4);

COMMIT;
```

While that transaction is open, a plain detach of 2008 from a second session, and then, with `\timing` on, a query on 2010 from a third:

```sql
/*Session 2*/
ALTER TABLE
    public.votes_part
DETACH PARTITION
    public.votes_2008;
```

```sql
/*Session 3*/
SELECT
    COUNT(*) AS votes
FROM public.votes_part AS v
WHERE v.creationdate >= CAST('2010-06-01' AS timestamp)
AND   v.creationdate <  CAST('2010-07-01' AS timestamp);
```

The detach waited for session 1, and the query on 2010 waited behind the detach for 2.8 seconds. Attach 2008 again, run the same three sessions with `CONCURRENTLY` on the detach in session 2, and the query on 2010 took its usual 150 ms.

```sql
DROP TABLE public.votes_part, public.votes_2008; /*If you're following along*/
```
