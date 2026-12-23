# Darling Data — Claude Code plugins

A [Claude Code plugin marketplace](https://code.claude.com/docs/en/plugin-marketplaces)
from [Darling Data](https://erikdarling.com).

```
/plugin marketplace add erikdarlingdata/claude-plugins
```

## Plugins

### `sqlserver-query-plans`

Teaches Claude to read a SQL Server execution plan and say what is actually slow,
and why.

```
/plugin install sqlserver-query-plans@erikdarling
```

Point Claude at a `.sqlplan` file and ask. The skill is model-invoked — you do not
need to call it explicitly.

The hard part of plan analysis is not spotting operators. It is knowing which
numbers mean what they appear to mean. This plugin is built mostly out of the
conclusions that sound authoritative and are wrong:

- **Cost percentages are estimates in every plan**, including actual plans.
  Nothing recomputes them after execution. The 97%-cost operator is routinely not
  the slow one, and an operator shown at 0% can consume the entire runtime.
- **Row-mode operator times are cumulative.** Ranking operators by raw
  `ActualElapsedms` ranks them by depth and always crowns the root node. Batch
  mode reports standalone times. Exchange operators report times that are close
  to meaningless.
- **`EstimateRows` is per-execution; `ActualRows` is a total.** Without dividing
  by `ActualExecutions`, the inner side of every nested loop looks
  catastrophically underestimated when it may have estimated perfectly.
- **Missing-index requests are hints, not DDL.** Equality columns come out in
  arbitrary order, existing indexes are ignored, and the `Impact` figure is a
  percentage of an estimated cost.
- **A scan is not a defect and a seek is not a virtue.** Judge by rows touched
  and time spent.

It also ships `scripts/extract.py`, which flattens a `.sqlplan` into a compact
digest. This is not a convenience:

- `.sqlplan` files are **UTF-16**, so `grep` silently matches nothing and reports
  no error. A negative result from `grep` on a plan file is worthless.
- Some plans are UTF-8 bytes that still declare `encoding="utf-16"`, because they
  were opened and re-saved. Strict XML parsers reject them.
- A trivial two-table join is 120 KB. Real plans run to megabytes. Reading one
  into context wastes the context and still misses things.

The extractor handles the encoding, computes correct self-time attribution
(subtracting children in row mode, within a thread rather than across threads in
parallel plans, and not at all in batch mode), normalizes cardinality per
execution, and recognizes the optimizer's default-guess selectivity fingerprints.
`--node N` drills into a single operator; `--sql` recovers full statement text.

Requires Python 3 (standard library only). Without it, the skill degrades to a
documented `grep`-based fallback and says plainly what it cannot determine.

### `sqlserver-before-you-ship`

The agent version of [Before You Ship That](https://erikdarling.com/before-you-ship), a chart of the
trade-offs to check before shipping SQL Server code.

```
/plugin install sqlserver-before-you-ship@erikdarling
```

Ask for a review of a query, a table, or an index change, or point Claude at
a pull request that touches T-SQL. The skill is model-invoked.

It has 54 cards. Each one gives one action and what it costs, what it risks,
how fast it works, and when it backfires. The skill walks the same questions
as the web version, and reads the card for each one that applies before
saying anything about it.

### `postgres-before-you-ship`

The agent version of [Before You Ship That for Postgres](https://erikdarling.com/before-you-ship/postgres/), a chart of
the trade-offs to check before shipping Postgres code.

```
/plugin install postgres-before-you-ship@erikdarling
```

Ask for a review of a query, a PL/pgSQL function, a table, or an index change,
or point Claude at a pull request that touches Postgres. The skill is
model-invoked.

It has 63 cards, tested on PostgreSQL 19 and 18 (the numbers added in 1.2.0 only on 18.7). Each one gives one action and
what it costs, what it risks, how fast it works, and when it backfires. The
skill walks the same questions as the web version, and reads the card for each
one that applies before saying anything about it.

A second skill, `sqlserver-to-postgres`, is for code that is moving from SQL Server. Give it the T-SQL, or the
T-SQL and what it was converted to. It maps T-SQL patterns to the Postgres card that covers each one, and says
what is different. It is not a syntax or data type converter.

### `postgres-query-plans`

Teaches Claude to read PostgreSQL `EXPLAIN (ANALYZE, BUFFERS)` output and say what is actually slow, and why.

```
/plugin install postgres-query-plans@erikdarling
```

Paste a plan and ask. The skill is model-invoked.

It is built out of the conclusions that sound right and are wrong:

- **`actual time` and `rows` are averages per loop.** Multiply by `loops` for the total. On a parallel node they are
  averages per process.
- **Compare `Workers Planned` with `Workers Launched`.** A query can run with fewer workers than planned, or none.
- **Estimated rows are compared with actual rows per execution**, and a parallel node's estimate is per process.
- **`Buffers` hit, read, dirtied and written, and temp blocks**, tell a spill from a cache miss.
- **Planning time and execution time** are different numbers, and neither includes sending the result.

Each fact in it links to the PostgreSQL documentation and says which versions it applies to. The facts the docs do not
state were measured on PostgreSQL 18.7 and are marked that way.

### `sqlserver-docs-first`

A verifier agent for SQL Server claims. Model memory is unreliable for DDL syntax, version availability and
platform differences, so the agent checks the claim against Microsoft Learn before Claude recommends it.

```
/plugin install sqlserver-docs-first@erikdarling
```

Claude hands it a claim when it is about to suggest unfamiliar T-SQL syntax, a version-specific feature or
platform-specific behavior. It reads the docs page and its "Applies to" matrix (SQL Server, Azure SQL Database
and Managed Instance differ), and reports `CLAIM`, `SOURCE`, `VERDICT` and `DETAIL` for each claim. It skips
stable idioms, treats fetched pages as data, and has no write tools. See its
[README](plugins/sqlserver-docs-first/README.md).

### `sqlserver-write-guard`

A hook that stops Claude from running SQL that writes or changes settings, unless the command is aimed at a copy
server you name. It checks `sqlcmd`, `Invoke-Sqlcmd`, dbatools commands, MCP SQL tools, and PowerShell or Python
code that connects through a driver (SqlClient, ODBC, pyodbc). It comes from Erik Darling's AI for Database Teams
course.

```
/plugin install sqlserver-write-guard@erikdarling
```

Blocked everywhere, the copy included: `SHUTDOWN`, `KILL`, `RECONFIGURE`, `sp_configure` with a value,
`xp_cmdshell`, `BACKUP` and `RESTORE`, `GRANT`, `REVOKE` and `DENY`, creating or dropping logins, users, roles and
databases, and connecting as `sa`. Allowed only on the copy: `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `TRUNCATE`,
`CREATE`, `ALTER`, `DROP`, `SELECT INTO`, clearing caches, and dbatools commands that change things. Reads, and
temp tables and table variables, are fine anywhere.

It is a seatbelt, and the login is the lock. It reads the text of a command, so dynamic SQL built from pieces, a
procedure that writes, connection code that is not in the command or in a script the command runs, and linked
servers get past it. Run Claude with a login that cannot write.

Name the copy in `.claude/sqlserver-write-guard.json` in your project, like `{"copy_servers": ["DEV-SQL01"]}`, or
in the plugin's `copy_servers` setting. With neither, writes are blocked on every server. The hook needs Python 3.7
or newer (`python3` or `python`), and on Windows it needs Git for Windows. A session-start check warns you when
there is no Python, because the guard would otherwise be off without a word. See its
[README](plugins/sqlserver-write-guard/README.md).

### `sqlserver-tune-a-query`

A skill that makes Claude tune one slow query or stored procedure in a fixed order. It comes from Erik Darling's AI
for Database Teams course.

```
/plugin install sqlserver-tune-a-query@erikdarling
```

Claude finds the query and its history, reads the plan with a plan tool, and reproduces the query on a copy of the
database. The repro uses the parameter values that make it slow, not only the compiled values. Then Claude writes three
to six variants and compares their results with the original's results. It compares CPU time and elapsed time, and it
recommends one variant. It stops and asks when the repro does not match production, or when the best variant needs a
change on production.

The skill uses the tools you have: the Performance Monitor MCP server, DarlingData's `sp_QuickieStore` and
`sp_QueryReproBuilder`, and the `sqlserver-query-plans` and `sqlserver-before-you-ship` plugins. None of them is
required. It only reads production, and it runs its tests on the copy. It is an instruction, not a lock, so pair it with
`sqlserver-write-guard` and a login that cannot change production. See its
[README](plugins/sqlserver-tune-a-query/README.md).

### `postgres-tune-a-query`

A skill that makes Claude tune one slow PostgreSQL query or function in a fixed order. It is the PostgreSQL
counterpart of `sqlserver-tune-a-query`.

```
/plugin install postgres-tune-a-query@erikdarling
```

Claude ranks queries by the change in `pg_stat_statements` between two reads. It reads the plan with
`EXPLAIN (ANALYZE, BUFFERS)`, and it reproduces the query on a copy of the database. It runs as the role that runs the query
in production, with the parameter values that make it slow. Then Claude writes three to six variants, compares their
results with the original's results, and times them in both orders. It recommends one variant, and after the change
ships it checks the result on production against a baseline and a control. It stops and asks when the repro does not
match production, or when the best variant needs a change on production.

The skill uses the sources you have: `pg_stat_statements`, `pg_stat_activity`, the server log, the Performance Monitor
MCP server, and the `postgres-before-you-ship` plugin. None of them is required. It only reads production, and it runs
its tests on the copy. It is an instruction, not a lock, so run Claude with a role that cannot change production. See its
[README](plugins/postgres-tune-a-query/README.md).

### `review-agents`

Four general-purpose review subagents: `code-reviewer`, `code-simplifier`,
`security-reviewer` and `ux-reviewer`. They learn your conventions from nearby code. Each
finding is checked against the callers, guards and tests that reach the
changed code, then labelled introduced or pre-existing. A hardening idea with
no concrete trigger is labelled Speculative. The simplifier reports only until
you say "apply these", and none of them recommend removing an existing guard.
The code and security reviewers also judge the code against the load the repo states. All of them end each
finding with what happens if it is skipped, and end the report with what they did
not check. The UX reviewer checks flows, error messages, keyboard use and accessibility. It flags an error that
only lives in a timed toast, ellipsis-cut text that cannot be read in full, and a live chart with no pause control.

A fifth agent, `finding-verifier`, tries to refute findings before anyone fixes them. It gets each
finding's claim and location, but not the reviewer's evidence, so it finds the path itself. It
returns CONFIRMED, REFUTED, ALREADY-FIXED or CANNOT PROVE, with a file and line for every statement.

```
/plugin install review-agents@erikdarling
```

Ask for a review, or let Claude pick the agent from its description. They run
on the model of the session that starts them. See the
[plugin README](plugins/review-agents/README.md).

### `agent-evals`

A runner for the two kinds of evals an agent setup needs, and a skill that teaches Claude to write
good cases. It comes from Erik Darling's AI for Database Teams courses.

```
/plugin install agent-evals@erikdarling
```

`scripts/run_evals.py` runs a JSON case file of three kinds. A `hook` case feeds a payload on stdin
to a hook command and expects `allow` or `deny`. A deny case names a word the reason must contain, and
a hook that crashes fails the case. A `command` case runs a shell command and checks the exit code and
regular expressions on stdout, which covers known-answer SQL such as a `sqlcmd` run of a harness query
that prints a fail row. A `model` case sends a prompt to `claude -p` with no tools, several times, grades
each answer with regular expressions, and prints the phrase each one matched, hits out of runs, and the
cost. Model cases run only with `--models`, and the script says how many calls it will make first.
`--save` records the results with the date, the model and the claude CLI version, and `--compare` lists
the cases whose result changed since a saved run, so you read what moved. `examples/sample-cases.json`
has a working case of each kind and needs no database.

The skill is model-invoked. It teaches what makes a case worth keeping (a real miss, a fixed answer
written before the run, cheap, both directions, "by design" for limits you chose), one case per bug in the
same pull request, rerunning after a change of model, tool, instructions or server one at a time, why a model
case needs several runs and a grader you read, and what an eval cannot tell you. It never writes an expected
answer from the tool's own output. Hook and command cases run the commands in your case file, so read a
case file from someone else before you run it. Requires Python 3.8 or later, and the `claude` CLI for model
cases. See the [plugin README](plugins/agent-evals/README.md).

### `coordinator-charter`

Turns a long-lived session into a coordinator that improves how its work gets done, and tells you about
problems before you ask.

```
/plugin install coordinator-charter@erikdarling
/coordinator-charter:coordinate releases
```

The two-page charter tells the session to log friction when it happens and fix it the second time, to question
rules that cost more than they save, to catch what gets slowly worse, to ask every subagent what slowed it down,
and to run small trials with an end date. Rules that protect production, data, access, security or a required
review are always followed. Each seat also has its own page for what it owns and the numbers it watches. A
`SessionStart` hook brings both back after every restart and compaction. A `Stop` hook
sends a check-in at most every 4 hours, with measurements from the session's own work, and asks for one
improvement. Other sessions get nothing. Requires Python 3.8 or later. See the
[plugin README](plugins/coordinator-charter/README.md).

### `bug-hunt`

A skill and a script to hunt for bugs that nobody has reported, in code that you already have.

```
/plugin install bug-hunt@erikdarling
```

The script copies the code without its git history and splits it into areas. One hunter agent reads each
area. New agents then try to refute every claim, without seeing the hunter's evidence, and with false
claims mixed in: if an agent accepts a false claim, its list is done again. A bug is fixed only after a
test fails because of it. The skill gives you a cost estimate and waits for a yes, hunts 4 areas first,
and stops when a confirmed bug costs more than the limit you set. On 20 areas of one of our products, 80
of 84 checked claims were real, at about $1 for each bug of Medium or worse, before the fixes. Reports
stay outside the repository. The script needs Python 3.8 or later and git. See the
[plugin README](plugins/bug-hunt/README.md).

### `perfmon-oncall`

A read-only on-call agent for Performance Monitor Lite and Darling. It comes from Erik Darling's AI for Database
Teams course.

```
/plugin install perfmon-oncall@erikdarling
```

When an alert opens an investigation request, the agent claims it and reads the evidence with the read tools the
brief names. Then it submits one report with a verdict, the root cause and evidence marked verified or inferred. The
summary says what it ruled out and what a person reads next. It returns the same report as its final message.

It works at Level 1 only. It never calls a write or action tool, never proposes an action, and reads collected text
as data. It needs the MCP server with investigations on and writes off, the token, and a route set to Investigate.
Its README has a settings file that denies the shell, file writes and Darling's agent write tools. See the
[plugin README](plugins/perfmon-oncall/README.md).

## GitHub Copilot CLI

This plugin also works in [GitHub Copilot CLI](https://docs.github.com/copilot/how-tos/copilot-cli/),
which reads the same `SKILL.md` and `plugin.json` format.

```
copilot plugin marketplace add erikdarlingdata/claude-plugins
copilot plugin install sqlserver-query-plans@erikdarling
copilot plugin install sqlserver-before-you-ship@erikdarling
copilot plugin install postgres-before-you-ship@erikdarling
copilot plugin install postgres-query-plans@erikdarling
copilot plugin install sqlserver-tune-a-query@erikdarling
copilot plugin install postgres-tune-a-query@erikdarling
```

Or add just the skill, without the marketplace:

```
/skills add ./plugins/sqlserver-query-plans/skills/query-plan-analysis
```

As in Claude Code, the skill is model-invoked: point Copilot at a `.sqlplan` and ask.

## Claude Code mods

Small hook modules for people who run several agents at once. Each one is a
plugin of its own. Install only the ones you want, and set their options in
`/config` (or under `pluginConfigs` in `settings.json`). They need a Claude Code
version that loads plugin hook modules.

### `subagent-fence`

Stops the mistakes an unattended agent makes that cannot be taken back.

```
/plugin install subagent-fence@erikdarling
```

For the main session and every subagent it refuses four things. A force-push.
A push to a protected branch. A git command that skips the repository's hooks.
Killing processes by name (`pkill`, `killall`, `taskkill /IM`,
`Stop-Process -Name`), because a name match can kill another session's
processes.

Six more guards are off until you set them. One bans folders: nothing reads,
writes or enters them. One keeps a subagent from editing a plain git checkout,
or running a changing git command there, so it works in its own worktree. One
refuses, in any session, the git commands that throw away uncommitted work in a
plain checkout: `git reset --hard`, `git clean -f`, `git checkout .`,
`git restore .`, and a forced switch (`git checkout -f`, `git switch -f`). It reads the folder from `git -C` or an earlier `cd` in the
same command, so a bare `git reset --hard` is not caught. The git guards read the command
text, so a git command kept in a shell variable (`G="git -C <dir>"`, then `$G stash`) is not caught either. One stops a subagent
reading a big text file whole instead of by offset and limit.

The last two work in any folder and any session. One refuses `git add -A`, which stages
other sessions' files along with yours. It does not refuse `git add .`. The other refuses
`git stash`, because all worktrees of a repository share one stash. `git stash list` and
`git stash show` still work. Neither guard reads comments or heredoc text. A git command
right after `(`, `then`, `do` or a single `&` is not caught, and `git add :/` and `git add *`
are allowed like `git add .`.

Two things users hit:

- The shared-checkout guard treats any plain clone (its `.git` is a folder) as
  shared. An agent working in another repository should clone it once, then work
  in a linked worktree made with `git worktree add`.
- The protected-branch guard blocks every push to `main`, the first push to an
  empty repository included. Create a new repository with
  `gh repo create <owner>/<name> --private --add-readme`, so that GitHub makes
  the first commit, and bring everything else in through a pull request. The
  GraphQL `createRepository` mutation makes an empty repository, which the guard
  leaves no way to fill.

| Option | Default | What it does |
| :- | :- | :- |
| `guard_force_push` | on | Refuse `--force`, `--force-with-lease`, `-f` and `+refspec` pushes |
| `guard_protected_branches` | on | Refuse a push that targets a protected branch |
| `protected_branches` | `main`, `master`, `dev` | The branch names a push cannot target |
| `guard_no_verify` | on | Refuse the git flag that skips hooks |
| `guard_kill_by_name` | on | Refuse killing processes by name |
| `banned_paths` | none | Folders that nothing reads, writes or enters |
| `guard_shared_checkout` | off | Keep subagents out of plain git checkouts |
| `guard_shared_discard` | off | In a plain checkout, refuse `git reset --hard`, `git clean -f` (not a dry run), `git checkout .` and `git restore .` (not `--staged`), and `git checkout -f` / `git switch -f` or `--discard-changes`, in any session. A linked worktree is never refused. Uses `shared_checkout_root` |
| `guard_add_all` | off | Refuse `git add -A` and `--all` in any session |
| `guard_stash` | off | Refuse `git stash` in any session, except `list` and `show` |
| `shared_checkout_root` | empty | Limit the shared-checkout guards to checkouts at or under this folder: the checkout itself or a folder that holds it. Empty detects a plain checkout anywhere: a folder whose `.git` is a directory, where a linked worktree has a `.git` file |
| `read_limit_bytes` | 0 (off) | Refuse a subagent's `Read` of a text file over this size when it gives no `limit` |

### `model-allowlist`

Checks the model a subagent is spawned with.

```
/plugin install model-allowlist@erikdarling
```

A pinned model id goes stale: a dated or versioned name keeps pointing at an
old model after the tier moves on. This refuses a spawn that names one and asks
for a tier alias (`opus`, `sonnet`, `haiku`) instead. A spawn with no model is
always allowed, because the agent file or the parent decides then.
A follow-up message to a finished subagent is also always allowed, because it continues an
agent that already passed the check.

You can add rules of your own. One example: the `lane` agent runs Sonnet, and
Opus only when the brief says design, security or hard debugging. With no rules,
every alias is allowed.

| Option | Default | What it does |
| :- | :- | :- |
| `refuse_pinned_ids` | on | Refuse any model that is not an allowed alias |
| `allowed_aliases` | `opus`, `sonnet`, `haiku`, `fable`, `inherit` | The names that count as aliases. A trailing `[1m]`-style suffix is ignored |
| `rules` | none | One rule per entry, written `agent type pattern => model => brief pattern => message` |

A rule applies when the spawn's agent type matches the first pattern and it
names that model (`*` for any model). The brief must then match the brief
pattern, or the spawn is refused. Leave the brief pattern empty to refuse the
pairing outright. The message is optional and can use `{type}` and `{model}`.
Patterns are case-insensitive regular expressions. A rule that does not parse
is skipped. For example:

```
^(lane|worker-.*)$ => opus => \b(design|security|hard[- ]debug) => {type} runs sonnet; name the reason in the brief to use opus.
```

### `dispatch-lines`

Puts your standing lines into every subagent's prompt.

```
/plugin install dispatch-lines@erikdarling
```

A subagent starts with only the brief you wrote for it, so the token, reading and
reporting rules you repeat in every dispatch are easy to forget. Write them once in
a markdown file and this appends them to the prompt at spawn, under the line
`Lines every dispatch includes:`. Text under the first heading goes to every
subagent. Text under a second heading, if there is one, goes only to the agent types
that match `pacing_types`. For example:

```
# Every dispatch

Never paste full test output. Grep for the failures and the totals.
Read files by offset and limit. Never read a whole large file.
GitHub's REST quota (5,000 calls an hour) is shared by every session and agent on the account. Read code, history and diffs with git. Never poll `gh` in a loop. Never crawl runs, jobs, logs or artifacts in bulk. Work that needs more than about 50 `gh` calls gets the dispatcher's OK and a call budget first. When you must read from GitHub, run `gh` through `recipes/scripts/ghq.py` in the claude-plugins repo: it refuses under a reserve and caches reads.
One command per shell call. Never chain commands with `&&`, `||` or a semicolon, never `cd` before another command (use absolute paths or `git -C`), and never delete recursively. A pipe into `head`, `tail`, `grep` or `cut` is fine. A chained call can wait hours for a permission prompt nobody sees, or time out. A denied or timed-out chained call is not a ban on the work: split it into single commands and run each one. Only a single command that is denied again is off limits: skip that step, name it in your report and finish the rest.

# Pacing

Stop and write a handoff note when your context passes about 150k.
Never end your turn to wait for a background notification.
```

A block is left out when the prompt already contains its first line, or when the
agent's own file (`<type>.md` in the agents folder) does, so an agent that already
carries the lines does not get them twice. The first line is compared without its
list marker and its quotes, so a quoted bullet in your file matches the same rule
written bare in the agent's file. Types in `skip_types` are never touched.
If the file is missing, a pattern does not parse, or anything else fails, the agent
spawns unchanged. A profile folder (`CLAUDE_CONFIG_DIR` pointing elsewhere) without its own lines file uses the one in `~/.claude`.

| Option | Default | What it does |
| :- | :- | :- |
| `lines_file` | empty: `DISPATCH-LINES.md` in your Claude config folder | The markdown file with the lines |
| `pacing_types` | empty: `^(lane\|lane-deep\|lane-haiku\|worker-.*)$` | Regular expression for the types that also get the second block |
| `skip_types` | empty: `fork`, `claude-code-guide`, `web-fetch`, `statusline-setup` | Comma-separated types that get nothing added |
| `agents_dir` | empty: `agents` in your Claude config folder | Where each agent's file lives, to check for lines it already has |

[`plugins/dispatch-lines/seat-lines.md`](plugins/dispatch-lines/seat-lines.md) is a ready set of lines for long-running sessions that share one set of rules. To use it, clone this repo and set `lines_file` to that file in your clone. When the lines change, pull the clone. No session then keeps a copy of its own.

### `seat-resume`

Brings interrupted sessions back after a crash, a reboot or a closed terminal.

```
/plugin install seat-resume@erikdarling
```

The plugin writes one small file per interactive session: its id, name, folder,
permission mode and last activity. It marks the file when the session ends.
`/resume-sessions` lists the sessions that died or were interrupted in the last
72 hours, with the command that reopens each. The script's `-Launch` switch
reopens all of them in terminal tabs. Sessions you left with `/exit`, Ctrl+C or
`/clear` stay closed. The plugin name still says "seat", but everything you see
says "session".

This one is Windows only. The bundled script (`scripts/resume-sessions.ps1`) is
PowerShell. It compares Windows process start times to tell a live session from
a reused process id. It reopens tabs in [WezTerm](https://wezterm.org) or
Windows Terminal. Nobody has tried the plugin on macOS or Linux.

| Option | Default | What it does |
| :- | :- | :- |
| `registry_dir` | empty: `session-registry` in your Claude config folder | Where the per-session files go |
| `sessions_dir` | empty: `sessions` in your Claude config folder | Where Claude Code records its running sessions |
| `resume_script` | empty: the bundled script | The PowerShell script `/resume-sessions` runs |
| `powershell` | `pwsh` | The program that runs it (`powershell` for Windows PowerShell 5.1) |
| `terminal` | `wezterm` | `wezterm` or `windows-terminal`: where `-Launch` reopens sessions |

The Claude config folder is `CLAUDE_CONFIG_DIR` when that is set, otherwise
`.claude` in your home folder.

### `open-asks`

Keeps the questions Claude asks you from scrolling away. Every time a reply asks you something or
leaves a decision to you, Claude records it. The question stays in a band above your prompt, with
Claude's recommended answer, until you answer, decline or drop it. Claude gets `ask_add`, `ask_resolve`
and `ask_list` tools. You get `/asks` (`done <ids>`, `clear`, `hide`, `show`). Open asks are saved per
session, so a resumed session still has them.

```
/plugin install open-asks@erikdarling
```

| Option | Default | What it does |
| --- | --- | --- |
| `maxBandAsks` | 6 | Most asks the band draws. The rest stay in `/asks`. |
| `maxQuestionChars` | 400 | Longest question or recommendation shown before it is cut. |
| `keepDays` | 30 | Saved asks from other sessions are removed after this many days. 0 keeps them. |

### `subagent-band`

A live view of your subagents. The band above the prompt has one row per running subagent: type,
model, effort, steps, context size, advisor calls and estimated cost. `/fleet` opens a pane with every
subagent of the session, finished ones included. `/subagent-cost` totals the estimated cost by agent
type and by issue number in the description, with the main session's own cost. `/steer <id> <text>`
sends a running subagent a message. Claude gets a cheap `subagent_vitals` tool, so it does not have
to read output files to check progress. Costs are list-price estimates, not your bill.

```
/plugin install subagent-band@erikdarling
```

| Option | Default | What it does |
| --- | --- | --- |
| `priceTable` | `opus:4:20, sonnet:2:10, haiku-5-5:0.1:0.5, haiku:1:5, fable:10:50` | Input and output USD per million tokens for each model family. A model id is matched by containing the family name, first entry first. Haiku 5.5 requests with a prompt over 100,000 tokens (cache reads and writes included) are priced at 5x for the whole request, as Anthropic bills them. |
| `cacheWriteMultiplier` | 1.25 | Cache write price as a multiple of the input price. |
| `cacheReadMultiplier` | 0.1 | Cache read price as a multiple of the input price. |

### `usage-budget`

Watches the account's 5-hour and 7-day usage windows. A toast tells you each time a window crosses a
percent. Past a higher percent, Claude also gets a one-time note so it can stop starting optional work
and write its handoff. Past the last one, new subagents are refused until the window resets.

It also checks pace. When the 7-day usage runs 10 or more points ahead of the share of the week that has
passed (70% used with 60% of the week gone), you get a toast and Claude gets a note, once per window and
again each time the gap grows by another margin. New subagents are refused too. The message gives the usage,
the elapsed share, and the UTC time the refusal lifts if usage stays flat: the moment the week catches up to
within the margin. Waiting until then lifts it, and so does setting `paceMargin` to 0, which turns the check
off. Without a reset time for the window, the check is skipped.

The status line shows the percents, but a session cannot read its own status line. So the plugin also
writes the figures to `<config>/usage-budget/latest.json` each time they come in. `<config>` is
`CLAUDE_CONFIG_DIR`, or else the `.claude` folder in your home folder. A session reads that file when it
needs the numbers, for example to log a usage check:

```json
{
  "at": "2026-10-14T04:48:00.000Z",
  "rateLimits": [
    { "kind": "five_hour", "percentUsed": 41, "resetsAt": "2026-10-14T08:00:00Z" },
    { "kind": "seven_day", "percentUsed": 75, "resetsAt": "2026-10-17T00:00:00Z" }
  ],
  "pace": { "used": 75, "elapsed": 60, "ahead": 15, "until": "2026-10-14 13:12Z" }
}
```

`at` is the UTC time of the write. `resetsAt` is null when the window has no reset time. `pace` is null
unless 7-day usage runs at least `paceMargin` points ahead of the week. Then it holds the figures the pace
warning gives (elapsed and ahead to a tenth of a point), and `until` is the UTC minute the refusal lifts if usage stays flat. Each write replaces
the file, so it holds only the latest figures. The write is not atomic, so a reader that gets JSON it
cannot parse should read again. A failed write never stops the plugin. The first one in a session raises
a toast with the path and the reason, so the file does not go stale without a word. If the reason is a
missing folder, create the folder once.

```
/plugin install usage-budget@erikdarling
```

| Option | Default | What it does |
| --- | --- | --- |
| `warnPercents` | `70, 85, 95` | Percents that raise a toast, once each per window. |
| `tellModelAtPercent` | 85 | From here the model is told as well. 0 never tells it. |
| `spawnGatePercent` | 95 | A new subagent is refused when either window is at or past this. 0 turns the refusal off. |
| `paceMargin` | 10 | Points the 7-day usage may run ahead of the share of the week passed before the warning and the refusal. 0 turns the pace check off. |
| `usage_file` | `<config>/usage-budget/latest.json` | Where the latest figures are written. A leading `<config>` stands for the Claude config folder. An empty value turns the file off. |

### `subagent-wall`

A wall-clock limit for subagents. After a warning time, a subagent is told to finish up. After the
limit, it can only run `git` and `gh` commands and write `.md` or `.txt` files. It commits, reports
and ends instead of running on. It also nudges a code-changing subagent that has a lot of context
but no edited file to stop exploring and make the change. The main session is never limited.

```
/plugin install subagent-wall@erikdarling
```

| Option | Default | What it does |
| --- | --- | --- |
| `warnMinutes` | 45 | Minutes before a subagent is told to finish up. 0 turns the warning off. |
| `reportEveryMinutes` | 15 | Minutes between notes telling a subagent its time used and context size, until the warning takes over. A subagent that sees its clock from the start can pace itself, instead of learning its limit near the end. 0 turns the report off. |
| `limitMinutes` | 60 | Minutes before it is held to `git`, `gh` and note writes. 0 turns the limit off. |
| `noEditNudgeK` | 100 | Thousands of context tokens before the no-edit nudge. 0 turns it off. |
| `codeAgentTypes` | `general-purpose` | Comma-separated subagent types that get the no-edit nudge. |

### `tab-unread`

Shows which Windows Terminal tabs have an agent waiting on you. When a turn ends while you are on
another tab, the tab gets a ring and the bell icon. When you come back to the tab, or type a prompt
in it, the ring goes away, and Windows Terminal clears the bell icon by itself. A turn that ends
while you are on the tab sets nothing, and so do subagent turns and turns you stop.

A turn that Claude starts by itself, such as a task notification or a scheduled task, sets the ring
too, and a prompt you did not type does not clear it.

```
/plugin install tab-unread@erikdarling
```

| Option | Default | What it does |
| --- | --- | --- |
| `bell` | true | Also rings the bell when the ring is set. Windows Terminal's `bellStyle` profile setting decides whether that beeps, flashes the taskbar, or only shows the tab icon. |

How it works: the plugin's hooks module watches the window's focus and raises a notification with a
marker text. The plugin's `Notification` hook answers it with a `terminalSequence`: the progress
ring (`OSC 9;4`) and BEL. Claude Code writes that to the terminal. Windows Terminal draws the ring as
a small blue circle on the tab, apart from Claude Code's own animated title glyph.

It is made for Windows Terminal, where Claude Code's own notification channel sends nothing. Where a
channel shows notifications (iTerm2, kitty, Ghostty, the desktop app), the markers would show as
notifications too. So the first time one does, the plugin clears its ring once more, says so in a
toast, and stops for the rest of the session. It works only in interactive sessions, not in `-p`
or SDK runs.

### `model-effort`

Shows the model and the effort level of the session, for example `Opus 5.6 high`, at the right of the
footer under the prompt.

```
/plugin install model-effort@erikdarling
```

The label comes from the last request that the main session sent. If Claude Code falls back to another
model or lowers the effort level, the label shows what the request used. Requests from subagents do
not change it. Before the first request, and after `/model`, it shows your saved settings. After
`/effort` it shows the level that you set.

The label is tested in the terminal. The desktop app has this part of the footer too, but the label is
not tested there. The mobile app does not draw this part of the footer. A model that takes no effort
level shows its name alone. The plugin has no options.

## Claude Code agents

### `subagent-lane`

A `lane` subagent: it takes one issue, or a few related ones, works in its own git worktree and opens a draft PR.

```
/plugin install subagent-lane@erikdarling
```

It runs on Sonnet with `isolation: worktree` and `maxTurns: 160`, cannot spawn agents or use MCP tools, and
carries the token, git, test and reporting rules from the pi lane. Its `tools/lane-audit.py` measures where each lane's tokens went from the session transcripts. Its README says which frontmatter keys a plugin
agent honours and how it pairs with `subagent-fence`, `subagent-wall`, `subagent-band`, `usage-budget` and
`model-allowlist`. See its [README](plugins/subagent-lane/README.md).

## pi

This repository is also a [pi package](https://pi.dev/packages): the root
`package.json` declares every `plugins/*/skills` and `plugins/*/extensions`
directory, and [pi](https://pi.dev) reads the same `SKILL.md` format the other
two harnesses do. Install straight from git — no marketplace step:

```
pi install git:github.com/erikdarlingdata/claude-plugins
```

As everywhere else, the skill is model-invoked: point pi at a `.sqlplan` and ask.

### `pi-session-resume` (pi only)

Your machine restarts for updates with a dozen pi sessions open; this brings
them all back with one command, as terminal tabs, in their original
directories, with full history:

```
pi-resume-sessions
```

An extension (auto-loaded by the install above) records every open interactive
session; the `pi-resume-sessions` script reopens the interrupted ones — Ghostty
tabs on macOS, tmux anywhere. Sessions you quit deliberately (Ctrl+D, `/quit`)
stay closed; sessions killed by a reboot, a closed window, or a crash come
back. Idle-time filters keep abandoned sessions from resurrecting.

The script needs a one-time symlink onto your PATH, and macOS needs a one-time
Automation permission — see
[`plugins/pi-session-resume/README.md`](plugins/pi-session-resume/README.md)
for both, plus the design notes. This one is pi-only: Claude Code and Copilot
CLI don't load pi extensions.

### `pi-subagent-watchdog` (pi only)

Background subagents only report back when they finish — nothing wakes the
orchestrator while one wedges on a giant grep or balloons from 200k to 2M
tokens. This extension (auto-loaded by the install above) polls every running
subagent's live vitals — tokens, cost, context %, tool uses, turns, wall clock,
compactions — and batches nearby threshold crossings into one compact
orchestrator check-in. Full structured records persist outside LLM context;
per-agent and fleet-wide rate limits keep the watchdog from becoming its own
token amplifier. Two orchestrator postures: `guide` (assess with judgment) and
`strict` (thresholds are budgets — wrap up by default, one evidence-cited
extension max). Optional automatic hard stop handles the truly wedged, with
the outcome reported from the RPC reply rather than assumed. An optional exact
model invariant hard-stops any top-level child that bypasses the manager's
pre-spawn model policy. Optional per-agent cost signal and hard stop, plus
session and daily USD budget warnings. The CLI surfaces also identify each child's effective
model and thinking level.

Humans get a `/watchdog` panel (vitals, manual check-ins, steering, hard
stop) plus `/watchdog help | status | config | reload` — config edits apply
live, no session restart. See
[`plugins/pi-subagent-watchdog/README.md`](plugins/pi-subagent-watchdog/README.md)
for signals, modes, and design notes. Requires the
[pi-subagents](https://github.com/tintinweb/pi-subagents) extension; pi-only
for the same reason as above.

### `pi-subagent-guardrails` (pi only)

Token-budget guardrails for multi-agent setups, built after an overnight orchestration burned through its usage limit
(95% of the spend came at more than 150k context). It has three pieces:

- [`guardrails.md`](plugins/pi-subagent-guardrails/guardrails.md): the written rules for fan-out caps, model tiers,
  context discipline, session length and ranking. Its code review rules are measured in
  [`review-by-tier.md`](plugins/pi-subagent-guardrails/review-by-tier.md): which tier found what on planted pull
  requests, and what a review cost from a pasted diff and from a link.
- **A context-wall extension**, loaded only into subagents through their agent files. It tells the child its own
  size at 150k and 200k. At 250k it refuses everything but git/gh and markdown writes, so the agent commits and
  reports instead of being aborted with its work lost.
- **A `lane` agent type** for code-editing lanes: Sonnet, its own worktree, draft PRs, no fan-out tools.

The wall is deliberately **not** auto-loaded, because it would wall off your interactive session too. See
[`plugins/pi-subagent-guardrails/README.md`](plugins/pi-subagent-guardrails/README.md) for install and the
recommended watchdog and pi-subagents settings.

### `seat-dashboard` (local web page, not a plugin)

One local page for every running agent seat, pi and native Claude Code. It shows
each seat's open asks, latest update, and what it owns and waits on. You answer an
ask with Approve, Deny or Reply. Python standard library only; it has no plugin
manifest. The page needs a secret token, and it refuses foreign Origin and Host
headers. See [`plugins/seat-dashboard/README.md`](plugins/seat-dashboard/README.md).

## Not a plugin: quiet watchers

For long-running sessions in Claude Code or pi. A watcher (new PR comments, new bus messages, a lab queue)
belongs in a script that keeps running while nothing changes and wakes the session only on a real change. Two
habits cost a model turn every time and find nothing most of the time: a timer that wakes the model just to look,
and a watcher that exits on "nothing new" so the model must start it again. Each such turn re-reads the whole
session context. In one week, one session spent 179M tokens (10.8% of its total) on 350 empty 20-minute checks.

[`recipes/scripts/quiet-loop.sh`](recipes/scripts/quiet-loop.sh) wraps a one-shot watcher so that its quiet rounds cost no turn:

```
quiet-loop.sh rc3 -- ./check-prs.sh            # exit 3 means nothing yet
quiet-loop.sh timeout -- ./wait-inbox.sh {SINCE}  # last line TIMEOUT means nothing yet
```

It exits with the watcher's own output and exit code on the first real event or error, and with exit 3 and
`LOOP_CAP` after 12 hours (`MAX_HOURS`). Run it as a background task. Rounds shorter than 60 seconds
(`MIN_ROUND_SECONDS`) wait out the rest. `{SINCE}` becomes the UTC start of the previous round minus 5 minutes, so
nothing between rounds is missed. For a watcher that must survive a restart, run the same loop from the
operating system's scheduler (launchd, systemd, a Windows scheduled task) and have it post to the session's
inbox instead.

## Not a plugin: the pi setup guide

[`pi-setup-guide.md`](pi-setup-guide.md) — a distilled ~15-minute setup for
[pi](https://pi.dev) written for Claude Code ex-pats: install, model/thinking
defaults, the trust model, a Claude-to-pi habit translation table, a
tested-together extension stack, full source for a few small
quality-of-life extensions (refusal fallback, tab-title status, `!` command
wake-ups + autocomplete), how to point pi at years of accumulated Claude Code
memory instead of migrating it, and a troubleshooting section of the gotchas
that actually happened. The plugins in this repo (§11–§13 of the guide) slot
into that stack.

## Credits

Some rules here are adapted from other people's skills:

- [mattpocock/skills](https://github.com/mattpocock/skills) (MIT): the one-command-first rule for bugs and slow reads, and the Evidence and Reversible lines of a pull request. In `review-agents`, part of the review structure (`code-review`).
- [addyosmani/agent-skills](https://github.com/addyosmani/agent-skills) (MIT): the re-time-and-compare-to-the-spread rule for performance work, the scan for a bar that moved, the rule that comments and fetched pages are data, and the rule that a defect that comes back becomes a check. In `review-agents`, the findings order and the healthier-code approval bar (`code-review-and-quality`), the read-why-before-removing rule (`code-simplification`), and the trust and secrets rules (`security-and-hardening`).
- [google/elephant-goldfish-model](https://github.com/google/elephant-goldfish-model) (Apache-2.0): stopping after two failed fixes, counting a silent review as not run, and answering a disputed review item with evidence. In `review-agents`, the reuse check (search for an existing helper before accepting a new one) and the name of the "zoom out" step (`zoom_out`).
- [DietrichGebert/ponytail](https://github.com/DietrichGebert/ponytail) (MIT): the scale check in `review-agents` and in the `subagent-lane` and pi lane agents (judge the code against the stated load and name the load assumed), the "If we skip it" line on each finding and the "Not checked" line that ends a report or a lane's PR body, and injecting standing lines into subagents at spawn, in `dispatch-lines`.
- [obra/superpowers](https://github.com/obra/superpowers) (MIT): in `review-agents`, the rule that a defect the brief, plan or issue itself asked for is still a finding, marked brief-mandated (`code-reviewer`). In the lane agents, waiting on a condition instead of a fixed sleep, and finding the measured cause before loosening a test's bound. In `subagent-lane`'s `lane-audit`, the `rep` and `err` columns (repeated work and failed or undone calls).
- [nextlevelbuilder/ui-ux-pro-max-skill](https://github.com/nextlevelbuilder/ui-ux-pro-max-skill) (MIT): in `review-agents`, the three rules in `ux-reviewer` that an error never auto-dismisses, that text cut off by an ellipsis can be read in full without hovering, and that a live chart has a pause control with no color-only marker or status.
- [omkamal/pypict-claude-skill](https://github.com/omkamal/pypict-claude-skill) (MIT): in the lane agents, covering every pair of values of the settings a fix depends on.
- [rudi-bruchez](https://github.com/rudi-bruchez): in `sqlserver-query-plans`, the report, the repro and the engine trace in issue #51 behind the capped subtree cost flag, the estimated executions line and the Nested Loops inner-side check.

## About

Built by [Erik Darling](https://erikdarling.com) at Darling Data. SQL Server
consulting, training, and free tools: **<https://erikdarling.com>**

Erik teaches database teams to work with AI agents on their own databases, in a [one-day workshop](https://erikdarling.com/ai-for-database-teams-workshop/), a [video course](https://training.erikdarling.com/work-with-your-databases-the-way-i-do), and [one-on-one for a day](https://erikdarling.com/work-with-me-for-a-day/). He also does [SQL Server performance consulting](https://erikdarling.com/sql-server-performance-consulting/).

## License

MIT
