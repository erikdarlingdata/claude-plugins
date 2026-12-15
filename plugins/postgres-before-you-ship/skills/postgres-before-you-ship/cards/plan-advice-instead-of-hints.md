# Plan advice, not hints

Where it sits in the chart: A query > Closes its transactions > It reads data > An existing query > "Want to force a plan?" (Plan advice on 19, and what to try first)

Postgres has never had query hints in core, and the usual advice is to fix what misled the planner instead: an index, statistics, a rewrite, and that's still the first move. **Postgres 19** adds a supported way to steer when it isn't enough: the `pg_plan_advice` module, in contrib.

Load it, and `EXPLAIN (PLAN_ADVICE)` prints the plan it chose as advice strings, like `INDEX_SCAN(v public.pk_votes__id)` or `JOIN_ORDER(f d)`. Set `pg_plan_advice.advice` to the parts you want kept, and the planner sticks to them. Its companion, `pg_stash_advice`, stores advice by query ID, so nobody has to set it for each query. It only applies in sessions that load the module and name the stash in `pg_stash_advice.stash_name`. That setting is empty by default, which turns the module off: in a test, stashed advice changed nothing until the session named the stash. `ALTER ROLE ... SET` or `ALTER DATABASE ... SET` can name it for you. On 18 and earlier, the closest thing is the `pg_hint_plan` extension, which isn't part of core.

`SET enable_nestloop = off` and its relatives aren't hints. They apply to every query in the session until someone sets them back, and they discourage a plan shape without forbidding it.

## What it costs

Loading the module (`shared_preload_libraries`, `session_preload_libraries`, or `LOAD` in one session), and owning every piece of advice from then on. It doesn't cover everything: aggregation methods and set operations like `UNION` are out of its reach.

## What it risks

Advice outliving the data it was written for. It constrains the planner, so when the data changes and a better plan exists, the advice keeps it from being chosen. Advice is also only read at planning time: a cached plan for a prepared statement or a PL/pgSQL function can keep running under old advice until `DISCARD PLANS` or a new session.

## How fast it works

Immediate. On the [LIMIT walk](a-limit-over-a-filtered-index-scan-means-a-missing-index.md) with no index to help, Postgres walked the primary key through all 9.46 million votes, 112,000 buffers, in 765 ms warm. With `SEQ_SCAN(v)` as advice, it scanned the table and sorted the five matches: 60,000 buffers, 270 to 290 ms. The index is still the real fix.

## When it backfires

Advice that can't apply doesn't fail, and doesn't warn by default either. `INDEX_SCAN(v no_such_index)` left the plan as it was, and the only sign was a comment in `EXPLAIN`: `/* matched, inapplicable, failed */`. Turn on `pg_plan_advice.feedback_warnings` while you're writing advice, and read the feedback before you trust it.

## Evidence

Demo code and measurements: [evidence/plan-advice-instead-of-hints.md](../evidence/plan-advice-instead-of-hints.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: pg_plan_advice](https://www.postgresql.org/docs/19/pgplanadvice.html)
- [PostgreSQL documentation: pg_stash_advice](https://www.postgresql.org/docs/19/pgstashadvice.html)
