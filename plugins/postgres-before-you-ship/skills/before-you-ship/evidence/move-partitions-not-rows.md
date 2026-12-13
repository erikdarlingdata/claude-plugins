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

Retiring 2008:

```sql
ALTER TABLE
    public.votes_part
DETACH PARTITION
    public.votes_2008
CONCURRENTLY;
```

Now `public.votes_2008` is a plain table to archive or drop. The same rows the hard way, on the original table, inside a transaction you roll back:

```sql
BEGIN;

DELETE FROM
    public.votes
WHERE creationdate < CAST('2009-01-01' AS timestamp);

ROLLBACK;
```

Pruning, in plain `EXPLAIN`: a filter on one month of `creationdate` scanned only `votes_2010`. A filter on `postid` alone got a Parallel Append over every remaining partition.

```sql
DROP TABLE public.votes_part, public.votes_2008; /*If you're following along*/
```
