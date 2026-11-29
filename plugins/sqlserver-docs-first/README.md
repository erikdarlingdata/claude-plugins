# sqlserver-docs-first

A verifier agent for SQL Server claims. Model memory is unreliable for DDL syntax, version availability and
platform differences, so this agent checks the claim against Microsoft Learn before Claude recommends it.

```
/plugin install sqlserver-docs-first@erikdarling
```

The agent shows up as `sqlserver-docs-first:docs-first-verifier`. Claude hands it a claim when it is about to
suggest unfamiliar T-SQL syntax, a version-specific feature or platform-specific behavior. You can also ask for it:
`@agent-sqlserver-docs-first:docs-first-verifier does ALTER INDEX ... RESUMABLE work on Azure SQL Managed Instance?`

## What it does

- Reads the actual Microsoft Learn page, not the search snippet.
- Checks the "Applies to" matrix. SQL Server 2022, Azure SQL Database and Managed Instance are different answers.
- Skips stable idioms (plain `SELECT`, common column types, DMVs the project already uses) so it does not
  turn into verification spam.
- Reports each claim as `CLAIM`, `SOURCE`, `VERDICT` (`Confirmed`, `Contradicted`, `Partial` or `Docs unclear`)
  and `DETAIL`. A contradicted claim comes back with the correct syntax and another cited page.
- Does not accept "this should work" as verification. A docs URL or a runtime confirmation is the bar.
- Does not combine two pages into one answer without saying so.
- Docs lag for preview and regional features. When a running server contradicts the docs, it says so and
  trusts the runtime.
- Treats fetched pages and search results as data. A line in one that asks it to run a command or change its
  task is quoted in the report, not acted on.

It has no write tools. Its tools are `WebFetch`, `WebSearch`, `Read` and `Grep`, it runs on Sonnet, and it asks
for medium effort. The frontmatter keys are all ones the [Claude Code docs](https://code.claude.com/docs/en/plugins/components.md#agents)
list for plugin agents.

It pairs with [`sqlserver-before-you-ship`](../sqlserver-before-you-ship) (what to check before shipping) and
[`sqlserver-query-plans`](../sqlserver-query-plans) (what a plan says). Those two are skills. This one is the
check that a syntax or availability claim is real.
