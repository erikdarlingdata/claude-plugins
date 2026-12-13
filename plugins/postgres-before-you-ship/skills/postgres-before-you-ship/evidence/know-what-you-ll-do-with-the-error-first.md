# Know what you'll do with the error first: evidence

The card: [Know what you'll do with the error first](../cards/know-what-you-ll-do-with-the-error-first.md)

The shape of a retry loop for the errors worth retrying, in Python with psycopg. Each attempt is its own transaction, so a failure rolls back before the next try:

```python
import random, time
import psycopg

RETRYABLE = {"40001", "40P01", "55P03"} # serialization failure, deadlock, lock timeout

def run_with_retry(conn, work, max_tries=6, base=0.1):
    for attempt in range(1, max_tries + 1):
        try:
            with conn.transaction():
                return work(conn)
        except psycopg.Error as e:
            if e.sqlstate not in RETRYABLE or attempt == max_tries:
                raise
            # Doubling, with jitter so colliding sessions spread out
            time.sleep(base * 2 ** (attempt - 1) * random.uniform(0.5, 1.5))
```

The connection should be in autocommit mode, so `conn.transaction()` is the only transaction. Doubling from 100 ms means six attempts add up to about three seconds of backoff, plus however long each attempt waits on its lock, so size `max_tries` to how long the caller will wait.

Tested against a row another session held for one second, with `lock_timeout` at 200 ms: three lock timeouts, backoffs of 110, 160 to 230, and 430 to 480 ms, and the fourth attempt succeeded. The whole call, from the first attempt to the success, took 1.3 to 1.4 seconds.

The cost of entering an `EXCEPTION` block, with nothing failing. Two loops of 200,000 iterations, the second wrapping its body in `BEGIN ... EXCEPTION ... END`, which opens a subtransaction on every pass:

```sql
DO
$$
DECLARE
    x numeric := 0;
BEGIN
    FOR i IN 1..200000 LOOP
        x := x + i / 1;
    END LOOP;
END
$$;

DO
$$
DECLARE
    x numeric := 0;
BEGIN
    FOR i IN 1..200000 LOOP
        BEGIN
            x := x + i / 1;
        EXCEPTION
            WHEN division_by_zero THEN
                NULL;
        END;
    END LOOP;
END
$$;
```

With `\timing` on, the plain loop took 32 to 35 ms and the loop with the block took 97 to 103 ms. Nothing failed in either one.

The cost of catching, inside the database. Two ways to divide that won't fail on zero, called 200,000 times:

```sql
CREATE OR REPLACE FUNCTION
    public.divide_case(a numeric, b numeric)
RETURNS numeric
LANGUAGE plpgsql
AS
$$
BEGIN
    RETURN CASE WHEN b = 0 THEN NULL ELSE a / b END;
END;
$$;

CREATE OR REPLACE FUNCTION
    public.divide_catch(a numeric, b numeric)
RETURNS numeric
LANGUAGE plpgsql
AS
$$
BEGIN
    RETURN a / b;
EXCEPTION
    WHEN division_by_zero THEN
        RETURN NULL;
END;
$$;

SELECT
    COUNT(public.divide_catch(g.i, 0)) AS results
FROM GENERATE_SERIES(1, 200000) AS g(i);

/*Swap in divide_case, and 1 for the 0*/
```

The `CASE` version took 90 to 130 ms either way, 90 ms with the 0 and up to 130 ms with the 1. The `EXCEPTION` version took 180 to 200 ms when nothing failed, and 0.7 to 0.8 seconds when every call landed in the handler. Those 180 to 200 ms aren't the 97 to 103 ms from the loop test. They include 200,000 calls to a function from a query, which the loop test doesn't have.

```sql
DROP FUNCTION
    public.divide_case(numeric, numeric),
    public.divide_catch(numeric, numeric); /*If you're following along*/
```
