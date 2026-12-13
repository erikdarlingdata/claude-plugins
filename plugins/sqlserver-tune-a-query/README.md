# SQL Server: Tune A Query

A skill that makes Claude tune one slow SQL Server query or stored procedure in a fixed order. Every test runs on a copy of the database. The skill comes from Erik Darling's AI for Database Teams course.

```
/plugin install sqlserver-tune-a-query@erikdarling
```

The skill is model-invoked. Name a slow query, a `query_id`, a procedure, or a slow screen, and ask why it is slow or how to make it faster.

## The steps

1. Find it. Claude gets the query text, its plans and its runtime history. It checks whether the query got slow on a specific day.
2. Read the plan. Claude uses a plan tool, not the XML, and writes down where the time goes.
3. Reproduce it on the copy. A repro script fills in the compiled parameter values, which are often not the values that make the query slow. Claude runs the compiled values first and then the slow values. If the repro does not match production, Claude stops.
4. Write variants. Claude writes three to six, one idea each, with the original first.
5. Compare the variants. Every plan is built for the compiled values first, as on production. Each variant runs once without timing, and then at least three timed runs. Claude compares the results of each variant with the original. It uses `EXCEPT` in both directions and a count of each distinct row. It compares CPU time and elapsed time.
6. Report. Claude shows the whole table and explains every variant whose results do not match. It recommends one variant and says where the remaining time goes.

The skill stops and asks in these cases:

- Claude does not know which server is the copy.
- Claude has no tool for step 1, 2 or 3.
- The repro does not match production.
- The best variant needs a change on production.
- Three rounds in a row did not make the query faster.

## What it uses

For each step, the skill uses the first tool in the row that you have. None of them is required. If Claude has no tool for step 1, 2 or 3, it stops and asks you.

| Step | Tools |
| :- | :- |
| Find it | The Performance Monitor MCP server (Lite or Darling), `sp_QuickieStore` or `sp_QuickieCache` from [DarlingData](https://github.com/erikdarlingdata/DarlingData), or the Query Store views |
| Read the plan | The `sqlserver-query-plans` plugin in this marketplace, the Performance Studio MCP server, or `analyze_query_plan` on the Performance Monitor MCP server |
| Reproduce it | `get_query_repro_script` on the Performance Monitor MCP server, Copy Repro Script in Performance Monitor, or `sp_QueryReproBuilder` from DarlingData |
| Write variants | The `sqlserver-before-you-ship` plugin in this marketplace, for ideas and their trade-offs |
| Compare | `sp_CompareQueryVariants` from [DarlingData](https://github.com/erikdarlingdata/DarlingData). If you cannot install it on the copy, the skill uses the same method in its own T-SQL |

## The copy

Steps 1 and 2 only read, and the skill tells Claude not to install anything on production. Steps 3 to 5 run queries, create indexes and drop them. The skill runs them only on the copy, which is a restored or cloned database on a server that no user depends on. The skill also tells Claude not to clear the buffer pool or the plan cache on a server that other people or other agents use.

The skill is an instruction, not a lock. Run Claude with a login that cannot change production. To block SQL writes on every server except the copy, also install the `sqlserver-write-guard` plugin from this marketplace.

The skill is for queries that read data. If the slow statement changes data, the skill asks you how to test it on the copy.

## Copilot CLI

The skill also works in GitHub Copilot CLI:

```
copilot plugin install sqlserver-tune-a-query@erikdarling
```
