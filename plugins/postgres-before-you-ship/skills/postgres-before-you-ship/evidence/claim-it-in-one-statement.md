# Claim it in one statement: evidence

The card: [Claim it in one statement](../cards/claim-it-in-one-statement.md)

A queue table with 100,000 jobs, autovacuum off so the churn shows up:

```sql
CREATE TABLE
    public.job_queue
(
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_key integer NOT NULL UNIQUE,
    status text NOT NULL DEFAULT 'ready',
    claimed_at timestamptz,
    claimed_by integer
)
WITH
(
    autovacuum_enabled = off
);

CREATE INDEX
    job_queue_ready
ON public.job_queue
    (id)
WHERE status = 'ready';

INSERT INTO
    public.job_queue
(
    job_key
)
SELECT
    g.i
FROM GENERATE_SERIES(1, 100000) AS g(i);

VACUUM ANALYZE public.job_queue;

/*Queued again: dropped, not an error*/
INSERT INTO
    public.job_queue
(
    job_key
)
VALUES
    (1)
ON CONFLICT (job_key)
DO NOTHING;
```

The claim, in one statement:

```sql
UPDATE
    public.job_queue AS q
SET
    status = 'working',
    claimed_at = NOW(),
    claimed_by = PG_BACKEND_PID()
WHERE q.id =
(
    SELECT
        q2.id
    FROM public.job_queue AS q2
    WHERE q2.status = 'ready'
    ORDER BY
        q2.id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
)
RETURNING
    q.id,
    q.job_key;
```

The subquery has to repeat `status = 'ready'` for the planner to use the partial index, and its plan is an Index Scan on `job_queue_ready` under a LockRows node. A worker that finds every waiting row locked gets zero rows back, not a wait.

Then 90,000 of the 100,000 jobs finish:

```sql
UPDATE
    public.job_queue AS q
SET
    status = 'done'
WHERE q.id <= 90000;
```

To see what a claim reads, the claim goes under `EXPLAIN (ANALYZE, BUFFERS)` inside a transaction that gets rolled back, so nothing is really claimed:

```sql
BEGIN;

EXPLAIN (ANALYZE, BUFFERS, COSTS OFF)
UPDATE
    public.job_queue AS q
SET
    status = 'working',
    claimed_at = NOW(),
    claimed_by = PG_BACKEND_PID()
WHERE q.id =
(
    SELECT
        q2.id
    FROM public.job_queue AS q2
    WHERE q2.status = 'ready'
    ORDER BY
        q2.id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
)
RETURNING
    q.id,
    q.job_key;

ROLLBACK;
```

With autovacuum off, the partial index still held entries for the 90,000 finished rows. The first claim read 1,082 buffers and the second read 266. Running the same `EXPLAIN` a second time is what shows the second number.

With the partial index dropped, the same claim walked the primary key past all 90,000 finished jobs (`Rows Removed by Filter: 90000`) and read about 181,000 buffers (180,994 on **Postgres 18** and 180,995 on **Postgres 19**):

```sql
DROP INDEX public.job_queue_ready;
```

Run the `EXPLAIN` again here. Then the index goes back, and a vacuum clears the finished rows out of it:

```sql
CREATE INDEX
    job_queue_ready
ON public.job_queue
    (id)
WHERE status = 'ready';

VACUUM public.job_queue;
```

The `EXPLAIN` once more read 20 buffers.

The race test used a second, small table of 400 jobs, with a counter for how many times each job ran:

```sql
CREATE TABLE
    public.job_race
(
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_key integer NOT NULL UNIQUE,
    status text NOT NULL DEFAULT 'ready',
    claimed_at timestamptz,
    claimed_by integer,
    done_count integer NOT NULL DEFAULT 0
);

CREATE INDEX
    job_race_ready
ON public.job_race
    (id)
WHERE status = 'ready';

INSERT INTO
    public.job_race
(
    job_key
)
SELECT
    g.i
FROM GENERATE_SERIES(1, 400) AS g(i);
```

Written as a SELECT and then an UPDATE, two sessions pick the same row:

```sql
/*Session 1*/
BEGIN;

SELECT
    jr.id
FROM public.job_race AS jr
WHERE jr.status = 'ready'
ORDER BY
    jr.id
LIMIT 1;

UPDATE
    public.job_race
SET
    status = 'working',
    claimed_by = 1
WHERE id = 1;

COMMIT;
```

```sql
/*Session 2*/
BEGIN;

SELECT
    jr.id
FROM public.job_race AS jr
WHERE jr.status = 'ready'
ORDER BY
    jr.id
LIMIT 1;

UPDATE
    public.job_race
SET
    status = 'working',
    claimed_by = 2
WHERE id = 1;

COMMIT;
```

Both sessions got id 1 back from the SELECT. The UPDATE in session 2 waited for session 1 to commit, then went ahead on the same row, so the job would run twice.

At 400 jobs the test ran four sessions at once, each with its own connection. Each one claimed a job, slept 10 ms for the work, marked it done, and committed, over and over until the claim found nothing. With `FOR UPDATE SKIP LOCKED` that transaction was:

```sql
/*Sessions 1 to 4, the same in each*/
BEGIN;

UPDATE
    public.job_race AS q
SET
    status = 'working',
    claimed_at = NOW(),
    claimed_by = PG_BACKEND_PID()
WHERE q.id =
(
    SELECT
        q2.id
    FROM public.job_race AS q2
    WHERE q2.status = 'ready'
    ORDER BY
        q2.id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
);

SELECT PG_SLEEP(0.01);

UPDATE
    public.job_race
SET
    status = 'done',
    done_count = done_count + 1
WHERE claimed_by = PG_BACKEND_PID()
AND   status = 'working';

COMMIT;
```

SELECT-then-UPDATE ran 951 and 952 jobs for 400, because the second worker's UPDATE waited for the first, then went ahead on the same row. More than 360 of the 400 jobs ran twice or more (367 and 372). With `FOR UPDATE` and no `SKIP LOCKED`, each job ran once, one worker at a time, in 4.7 to 5 seconds. With `SKIP LOCKED`, each job ran once in 1.2 to 1.5 seconds. SELECT-then-UPDATE finished in 4.8 and 4.7 seconds, but with the duplicate runs.

The `REPEATABLE READ` failure needs a snapshot older than another worker's claim. Session 1 takes its snapshot, session 2 claims a row and commits, and then session 1 claims:

```sql
/*Session 1*/
BEGIN ISOLATION LEVEL REPEATABLE READ;

SELECT
    COUNT(*) AS jobs
FROM public.job_race AS jr;

UPDATE
    public.job_race AS q
SET
    status = 'working',
    claimed_at = NOW(),
    claimed_by = PG_BACKEND_PID()
WHERE q.id =
(
    SELECT
        q2.id
    FROM public.job_race AS q2
    WHERE q2.status = 'ready'
    ORDER BY
        q2.id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
);

ROLLBACK;
```

```sql
/*Session 2*/
UPDATE
    public.job_race AS q
SET
    status = 'working',
    claimed_at = NOW(),
    claimed_by = PG_BACKEND_PID()
WHERE q.id =
(
    SELECT
        q2.id
    FROM public.job_race AS q2
    WHERE q2.status = 'ready'
    ORDER BY
        q2.id
    LIMIT 1
    FOR UPDATE SKIP LOCKED
);
```

Session 1 failed with `could not serialize access due to concurrent update`. In the four-session test at `REPEATABLE READ`, 15 of the 400 claims failed that way on **Postgres 19** and 13 on **Postgres 18**, and a retry got a fresh snapshot and the next row. The count depends on how the sessions line up, and a second set of runs had 35 to 70 fail. The `SKIP LOCKED` run at `REPEATABLE READ` took 1.3 seconds on **Postgres 19** and 1.5 on **Postgres 18**.

For the stuck-row case, a reclaim that picks up anything claimed more than ten minutes ago:

```sql
UPDATE
    public.job_queue AS q
SET
    status = 'ready',
    claimed_at = NULL,
    claimed_by = NULL
WHERE q.status = 'working'
AND   q.claimed_at < NOW() - CAST('10 minutes' AS interval);
```

```sql
DROP TABLE public.job_queue, public.job_race; /*If you're following along*/
```
