# Constraints help the planner

Where it sits in the chart: A table > A new table > "NULLs, defaults, constraints?" (They help plans too, some of them)

`NOT NULL`, uniqueness, and `CHECK` constraints look like correctness features. Some of them are also information the planner gets to reason with. A unique index lets Postgres drop a LEFT JOIN that can't change the result. `NOT NULL` on both sides is what lets **Postgres 19** turn [NOT IN](not-exists-says-what-you-mean.md) into an anti join, along with a `LEFT JOIN` that checks some other `NOT NULL` column of the joined table for `IS NULL`.

`CHECK` constraints mostly don't help plans, which is different from SQL Server. With `constraint_exclusion` at its default, `partition`, Postgres only looks at them for inheritance children and `UNION ALL` branches. Declarative partitions are pruned by their bounds, not by `CHECK` constraints. Foreign keys can't remove joins the way they can in SQL Server. They do improve the planner's row estimates for joins on the key columns, and they cost you on the parent side: every delete or key change on a parent row has to look for children, so index the child's foreign key columns.

## What it costs

Constraints cost validation on writes, and uniqueness costs an index. That's the honest bill for data that stays trustworthy and plans that get to assume things.

## What it risks

A constraint added `NOT VALID` skips checking the rows already there, and the planner can't rely on it until `VALIDATE CONSTRAINT` runs. With `constraint_exclusion = on`, a query for an impossible status still scanned the table while the `CHECK` was `NOT VALID`, and skipped the scan entirely after it was validated.

## How fast it works

Immediate for new tables. Deleting 100 parent rows took 3.3 seconds when the child table had no index on its foreign key column, all of it in the foreign key's trigger, and 2 ms with one.

On a live table, add the constraint `NOT VALID` in its own short transaction, then `VALIDATE` it. The `NOT VALID` step still takes an `ACCESS EXCLUSIVE` lock for a moment, so give it a `lock_timeout` the way [the cheap ALTERs](some-alters-are-free-some-aren-t.md) get one. A plain `ADD CONSTRAINT ... CHECK` on five million rows held a lock that made a one-row SELECT wait for the whole 0.75-second scan. `VALIDATE` did the same scan while the SELECT ran in about 1 ms.

## When it backfires

Turning on `constraint_exclusion` for every query to get the `CHECK` benefit. It makes the planner test every query's conditions against every table's constraints, on every plan, to save a scan only when a query asks for something the constraints say can't exist. Set it for the session or role that runs those queries, if any do.

## Evidence

Demo code and measurements: [evidence/constraints-help-the-optimizer.md](../evidence/constraints-help-the-optimizer.md). Open it to quote a number or run the demo.

## Reading

- [PostgreSQL documentation: Constraints](https://www.postgresql.org/docs/current/ddl-constraints.html)
- [PostgreSQL documentation: constraint_exclusion](https://www.postgresql.org/docs/current/runtime-config-query.html#GUC-CONSTRAINT-EXCLUSION)
- [PostgreSQL documentation: ALTER TABLE (NOT VALID, VALIDATE CONSTRAINT)](https://www.postgresql.org/docs/current/sql-altertable.html)
