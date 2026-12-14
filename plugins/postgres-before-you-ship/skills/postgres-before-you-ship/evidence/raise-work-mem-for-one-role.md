# Raise work_mem for one role: evidence

The card: [Raise work_mem for one role](../cards/raise-work-mem-for-one-role.md)

Measured on **Postgres 18.7**, default settings (`work_mem` 4MB, `hash_mem_multiplier` 2, `log_temp_files` -1, `max_parallel_workers_per_gather` 2). The machine has 32 cores. Timings from two passes of the script differed by up to 40% for the same query and setting, so compare settings inside one pass.

Two databases, two roles, and a two-million-row table:

```sql
CREATE DATABASE wm_demo;
CREATE DATABASE wm_other;
CREATE ROLE app_reports LOGIN;
CREATE ROLE app_oltp LOGIN;

CREATE TABLE public.wm_orders
(
    id integer PRIMARY KEY,
    customer_id integer NOT NULL,
    amount numeric(19, 2) NOT NULL,
    notes char(100) NOT NULL DEFAULT 'x'
);

INSERT INTO
    public.wm_orders
(
    id,
    customer_id,
    amount
)
SELECT
    g.i,
    CAST((CAST(g.i AS bigint) * 7919) % 50000 AS integer),
    ((CAST(g.i AS bigint) * 104729) % 1000003) / 100.0
FROM GENERATE_SERIES(1, 2000000) AS g(i);

VACUUM (ANALYZE) public.wm_orders;

GRANT SELECT ON public.wm_orders TO app_reports, app_oltp;

/*A second copy to join to. A self-join on the key is removed by the planner in Postgres 18*/
CREATE TABLE public.wm_orders_b AS SELECT id, customer_id FROM public.wm_orders;
ALTER TABLE public.wm_orders_b ADD PRIMARY KEY (id);
VACUUM (ANALYZE) public.wm_orders_b;
```

The table is 284 MB. The test query sorts three columns and skips the rows, so only the sort is timed. Parallelism was off for the sort timings:

```sql
SET max_parallel_workers_per_gather = 0;

EXPLAIN (ANALYZE, COSTS OFF, BUFFERS)
SELECT id, customer_id, amount
FROM public.wm_orders
ORDER BY customer_id, amount
OFFSET 1999990;
```

## Log the temporary files, for one role in one database

```sql
ALTER ROLE app_reports IN DATABASE wm_demo SET log_temp_files = 0;

SELECT
    d.setdatabase <> 0 AS has_db,
    d.setrole <> 0 AS has_role,
    d.setconfig
FROM pg_db_role_setting AS d;
```

One row, with `setconfig` `{log_temp_files=0}`. A new session as `app_reports` in `wm_demo` showed `SHOW work_mem` 4MB and `SHOW log_temp_files` 0. As `app_oltp`, `SET log_temp_files = 0` failed with `permission denied to set parameter "log_temp_files"`.

Before the three runs of the sort, `pg_stat_database` showed 5 temporary files and 68,116,224 bytes for `wm_demo`. After, 8 and 218,545,920, so three files and 150,429,696 bytes:

```sql
SELECT temp_files, temp_bytes FROM pg_stat_database WHERE datname = 'wm_demo';
```

Each run plan said `Sort Method: external merge  Disk: 48968kB` and took 1,028, 1,048 and 1,050 ms. The server log had three new lines like this one, 50,143,232 bytes each, followed by a `STATEMENT:` line with the query:

```text
LOG:  temporary file: path "base/pgsql_tmp/pgsql_tmp13004.0", size 50143232
```

## Raise it for the role in that database

```sql
ALTER ROLE app_reports IN DATABASE wm_demo SET work_mem = '256MB';
```

A session as `app_reports` opened before the `ALTER` and held open for four seconds showed `4MB` when it ran `SHOW work_mem` afterwards. New sessions:

| Session | `SHOW work_mem` |
| --- | --- |
| `app_reports` in `wm_demo` | 256MB |
| `app_reports` in `wm_other` | 4MB |
| `app_oltp` in `wm_demo` | 4MB |
| `postgres` in `wm_demo` | 4MB |

The sort now printed `Sort Method: quicksort  Memory: 111653kB` and took 1,211, 1,207 and 1,211 ms. `pg_stat_database` did not change, and the log had no new temporary file line. An earlier pass of the same test, at 4MB then 256MB: 1,476, 1,415 and 1,407 ms against 1,517, 1,532 and 1,539 ms.

## Wide rows

```sql
SET work_mem = '1GB';

EXPLAIN (ANALYZE, COSTS OFF)
SELECT *
FROM public.wm_orders
ORDER BY customer_id, amount
OFFSET 1999990;
```

Three runs each:

| `work_mem` | Sort method | Time |
| --- | --- | --- |
| 4MB | external merge, Disk: 246640kB | 1,385, 1,354, 1,356 ms |
| 256MB | external merge, Disk: 246544kB | 1,354, 1,380, 1,355 ms |
| 1GB | quicksort, Memory: 314777kB | 1,197, 1,202, 1,200 ms |

On the earlier pass, 4MB took 1,811, 1,931 and 1,722 ms and 256MB took 1,407, 1,443 and 1,419 ms.

## Each sort node and each worker has its own limit

Two sorts in one query, with a `work_mem` of 150MB:

```sql
SET work_mem = '150MB';

EXPLAIN (ANALYZE, COSTS OFF)
SELECT
    max(a),
    max(b)
FROM
(
    SELECT
        row_number() OVER (ORDER BY customer_id, amount) AS a,
        rank() OVER (ORDER BY amount, id) AS b
    FROM public.wm_orders
) AS s;
```

One Sort used `Memory: 127278kB` and the other `Memory: 111653kB`, 238,931 kB together.

A parallel sort with a `work_mem` of 64MB, planner costs lowered so the plan uses workers:

```sql
SET work_mem = '64MB';
SET parallel_setup_cost = 0;
SET parallel_tuple_cost = 0;
SET min_parallel_table_scan_size = 0;

EXPLAIN (ANALYZE, COSTS OFF)
SELECT id, customer_id, amount
FROM public.wm_orders
ORDER BY customer_id, amount
OFFSET 1999990;
```

The plan had `Workers Launched: 2`. The leader's Sort printed `Sort Method: external merge  Disk: 29304kB`, and the workers printed `Sort Method: quicksort  Memory: 24806kB` and `Memory: 24816kB`. On the earlier pass, with the same settings, the three sorts used 48,147, 45,767 and 42,316 kB in memory.

## hash_mem_multiplier

```sql
SET work_mem = '4MB';
SET hash_mem_multiplier = 1.0; /*then 2.0, then 4.0*/
SET max_parallel_workers_per_gather = 0;
SET enable_mergejoin = off;
SET enable_nestloop = off;

EXPLAIN (ANALYZE, COSTS OFF)
SELECT count(*)
FROM public.wm_orders AS a
JOIN public.wm_orders_b AS b
  ON b.id = a.id;
```

| Setting | Hash node | Time |
| --- | --- | --- |
| `work_mem` 4MB, multiplier 1.0 | Batches: 32, Memory Usage: 3232kB | 837 ms |
| 4MB, 2.0 (the default) | Batches: 16, Memory Usage: 6449kB | 816 ms |
| 4MB, 4.0 | Batches: 8, Memory Usage: 12897kB | 819 ms |
| 8MB, 1.0 | Batches: 16, Memory Usage: 6449kB | 798 ms |

The earlier pass gave 1,099, 1,064, 1,056 and 1,049 ms.

With `log_temp_files = 0` set for the session, the join at `work_mem` 4MB and the default multiplier left 30 new lines in the server log. Each temporary file was 2,993,352 bytes.

```sql
ALTER ROLE app_reports IN DATABASE wm_demo RESET work_mem;
ALTER ROLE app_reports IN DATABASE wm_demo RESET log_temp_files;
DROP DATABASE wm_demo; /*If you're following along*/
```

Not measured: PostgreSQL 19, and anything on a pooler.

The card gives seconds where this file gives milliseconds: 1,028 to 1,050 ms is 1.03 to 1.05 seconds, 1,207 to 1,211 ms is 1.21, 1,354 to 1,385 ms is 1.35 to 1.38, 1,197 to 1,202 ms is 1.20, 1,407 to 1,476 ms is 1.41 to 1.48, and 1,517 to 1,539 ms is 1.52 to 1.54.
