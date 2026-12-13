# Only search what was asked for

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "Is it a search with optional filters?" (Any combination of parameters, where NULL means "don't filter on this")

Search screens with a pile of optional filters usually turn into one query with a pile of `(column = $1 OR $1 IS NULL)` predicates. In a PL/pgSQL function, or any statement the driver prepares, Postgres plans the first five runs with the actual values. Those custom plans fold away the filters nobody used, so they seek.

After that, Postgres compares a generic plan, built without knowing any values, against the average cost of the custom ones. If the first five searches were broad and expensive, the generic plan looks no worse and wins. A generic catch-all plan has to return correct results for every combination, so it can't seek on any of them, and every search after that scans the table.

Two fixes work. One is `plan_cache_mode = force_custom_plan` on the function, which plans with the values passed, every time. The other is dynamic SQL that only includes the filters someone used, run through `EXECUTE ... USING` with parameters.

## What it costs

`force_custom_plan` costs a planning pass on every call: 0.1 to 0.3 ms for the user search here, and 0.6 ms for the first one in a session. That's usually fine, until the search runs constantly or has a lot of joins to plan. Dynamic SQL costs developer time instead: you're building and testing a query that doesn't exist until runtime, so print it while you work.

## What it risks

Doing dynamic SQL the wrong way. Concatenating values into the string, instead of passing them with `USING`, is open to SQL injection, strings especially. When a value or a name has to go into the text, build it with `format()`, using `%L` for values and `%I` for identifiers.

## How fast it works

Immediately. After five broad searches, a search by one user went from about a second on the generic plan to 0.5 ms with either fix.

## When it backfires

Dynamic SQL from the app usually gets prepared by the driver: psycopg and pgjdbc both prepare a statement once it has run five times, and Postgres then plans it the way it plans a function. Each combination of filters can still go generic.

In a test, five searches across all of history switched the date-only query to a generic index scan. That suited one recent week, in 18 to 23 ms, but took 2.1 to 2.3 seconds for all of history, where a fresh plan scanned in 1.35. PL/pgSQL's `EXECUTE` doesn't cache plans, so it doesn't have this problem.

## Evidence

Demo code and measurements: [evidence/only-search-what-was-asked-for.md](../evidence/only-search-what-was-asked-for.md). Open it to quote a number or run the demo.

## Reading

- [The Only Thing Worse Than Optional Parameters For SQL Server Query Performance](https://erikdarling.com/the-only-thing-worse-than-optional-parameters/)
- [Dynamic Search Conditions in T-SQL](https://www.sommarskog.se/dyn-search.html)
- [PostgreSQL documentation: PREPARE (custom and generic plans)](https://www.postgresql.org/docs/current/sql-prepare.html)
