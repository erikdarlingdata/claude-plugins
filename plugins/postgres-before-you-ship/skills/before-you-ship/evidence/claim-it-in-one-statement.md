# Claim it in one statement: evidence

The card: [Claim it in one statement](../cards/claim-it-in-one-statement.md)

A queue table:

```sql
CREATE TABLE
    public.job_queue
(
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_key integer NOT NULL UNIQUE,
    status text NOT NULL DEFAULT 'ready',
    claimed_at timestamptz,
    claimed_by integer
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
FROM GENERATE_SERIES(1, 10000) AS g(i);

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

The race in the speed row came from four Python threads, each with its own connection, each claiming, sleeping 10 ms for the work, and marking the job done, all in one transaction. SELECT-then-UPDATE ran 951 and 952 jobs for 400, because the second worker's UPDATE waited for the first, then went ahead on the same row.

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
DROP TABLE public.job_queue; /*If you're following along*/
```
