# Variables don't hide their values. Generic plans do.

Where it sits in the chart: A query > Closes its transactions > It reads data > A new query > "Filtering on a variable in PL/pgSQL?" (DECLARE v_x ...; then WHERE column = v_x)

A variable in a PL/pgSQL function doesn't hide its value from Postgres. Each SQL statement in the function runs as a prepared statement, with the variables as its parameters, and the first five calls get plans built with the actual values. A rare value gets an index scan, and a common one gets a scan of the table.

The generic plan is what hides them. After five calls, Postgres compares a plan built without any values against the average cost of the custom ones. If those five were all common, expensive values, the generic plan looks no worse, wins, and stays. From then on every value gets the same plan, whether it matches 28 rows or 2.6 million.

The fix is `plan_cache_mode = force_custom_plan` set on the function, so every call plans with its values. `EXECUTE ... USING` works too, because it never caches a plan.

## What it costs

Nothing, until the plan goes generic. Then `force_custom_plan` costs a planning pass on every call, which was under a millisecond for this statement.

## What it risks

Testing it a few times and calling it fine. The first five calls on a connection always get custom plans, so a quick test never sees the generic plan the sixth can switch to. With a connection pool, whichever calls a connection happens to serve decide it, and once it's generic it stays generic.

## How fast it works

The next call. After five calls for the common type, the rare type took 840 to 1,250 ms on the generic plan, a parallel scan of 3.68 million rows. With `force_custom_plan` on the function, it took 0.7 ms.

## When it backfires

`SET LOCAL plan_cache_mode` inside the function body, instead of on the function. It fixes the function, and it stays set for the rest of the caller's transaction, so everything the caller runs after it plans fresh too. Set on the function, the old value comes back when the function returns.

## Evidence

Demo code and measurements: [evidence/variables-don-t-hide-their-values.md](../evidence/variables-don-t-hide-their-values.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: PL/pgSQL plan caching](https://www.postgresql.org/docs/current/plpgsql-implementation.html#PLPGSQL-PLAN-CACHING)
- [PostgreSQL documentation: CREATE FUNCTION](https://www.postgresql.org/docs/current/sql-createfunction.html)
