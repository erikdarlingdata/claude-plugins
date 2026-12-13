# Most functions hide their work

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "Are you calling a function?" (PL/pgSQL, SQL functions, and their labels)

Functions are how developers keep logic in one place, and in Postgres what they cost the calling query depends on the language they're written in and on labels most people never set:

- A PL/pgSQL function is a black box to the planner. In the plan it's a name in a Filter or an Output line, none of its work shows, and it runs once for every row that needs it.
- A set-returning PL/pgSQL function (`RETURNS SETOF` or `RETURNS TABLE`) runs to the end and stores every row it returns before the query reads the first one. The planner guesses 1,000 rows, whatever comes back.
- A `LANGUAGE sql` function whose body is a single SELECT (with no FROM, for one that returns a single value) can be inlined: the planner pastes the body into the calling query and plans it like a view, which makes it the good kind.

Then there are the labels. Every function is `VOLATILE` and `PARALLEL UNSAFE` unless it says otherwise. `VOLATILE` means Postgres calls it for every row, never uses it as an index condition, and won't inline a set-returning one. `PARALLEL UNSAFE` rules out a parallel plan for the whole query, even when the function got inlined.

## What it costs

Labels cost nothing: `ALTER FUNCTION ... STABLE PARALLEL SAFE` doesn't touch the code. Rewriting a PL/pgSQL function in `LANGUAGE sql` means one SELECT, with no variables, loops or exception blocks. A set-returning one also needs `STABLE` or `IMMUTABLE` to inline.

## What it risks

Rewrites change results if you're careless. Calling a set-returning function with `CROSS JOIN LATERAL` drops every outer row it returns nothing for. A function for each user's latest badge, over the 72,308 users with a reputation of 1,000 or more, returned 63,039 users with `CROSS JOIN LATERAL` and all 72,308 with `LEFT JOIN LATERAL ... ON true`, the one that keeps users with no badges.

## How fast it works

Immediate. On **Postgres 19**:

- A PL/pgSQL date function in a WHERE clause went from a Seq Scan, 128 to 136 ms, to an Index Only Scan, 0.5 ms, once it was labeled `STABLE`.
- A PL/pgSQL test on 3.7 million posts took 2.1 to 2.5 seconds serially and 1.4 to 1.5 seconds once labeled `PARALLEL SAFE`. The same test as an inlined SQL function, also labeled, took 0.9 to 1.1 seconds.
- Looking up one question through a set-returning function took 2 to 3.7 seconds in PL/pgSQL and 0.03 ms in SQL.

**Postgres 18** ran the same plans, a little slower.

## When it backfires

Labels that lie. `IMMUTABLE` tells Postgres it can run the function once, while planning, and keep the answer. A function labeled `IMMUTABLE` that read a setting from a table had its result baked into a prepared statement as a constant. After the setting changed, the prepared statement kept counting 803 users where the right answer was 291. A function that reads tables is `STABLE` at most, and one that changes anything or calls `RANDOM()` is `VOLATILE`.

## Evidence

Demo code and measurements: [evidence/most-functions-hide-their-work.md](../evidence/most-functions-hide-their-work.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Function Volatility Categories](https://www.postgresql.org/docs/current/xfunc-volatility.html)
- [PostgreSQL documentation: Parallel Safety](https://www.postgresql.org/docs/current/parallel-safety.html)
- [PostgreSQL documentation: Function Optimization Information](https://www.postgresql.org/docs/current/xfunc-optimization.html)
