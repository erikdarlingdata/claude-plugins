# Plan advice, not hints: evidence

The card: [Plan advice, not hints](../cards/plan-advice-instead-of-hints.md)

On **Postgres 19**, with the Stack Overflow 2010 database. What the planner chose, as advice:

```sql
LOAD 'pg_plan_advice';

EXPLAIN (COSTS OFF, PLAN_ADVICE)
SELECT
    v.id,
    v.votetypeid
FROM public.votes AS v
WHERE v.postid = 4000000
ORDER BY
    v.id
LIMIT 5;
```

The output ends with `Generated Plan Advice:`, here `INDEX_SCAN(v public.pk_votes__id)` and `GATHER_MERGE(v)`. Now steer it:

```sql
SET pg_plan_advice.advice = 'SEQ_SCAN(v)';

EXPLAIN (ANALYZE, BUFFERS)
SELECT
    v.id,
    v.votetypeid
FROM public.votes AS v
WHERE v.postid = 4000000
ORDER BY
    v.id
LIMIT 5;

RESET pg_plan_advice.advice;
```

The plan switched to a Parallel Seq Scan under a Sort, and ended with `Supplied Plan Advice: SEQ_SCAN(v) /* matched */`. On **Postgres 18**, `LOAD 'pg_plan_advice'` fails, because the module doesn't exist there.
