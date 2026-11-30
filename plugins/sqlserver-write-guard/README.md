# sqlserver-write-guard

A hook that stops Claude Code from running SQL that writes or changes settings, unless the command is aimed at a
copy server you name. It checks `sqlcmd`, `osql`, `Invoke-Sqlcmd`, dbatools commands, and MCP tools that take a
SQL query. It comes from Erik Darling's AI for Database Teams course.

```
/plugin install sqlserver-write-guard@erikdarling
```

It is a seatbelt. The login is the lock. A clever enough command can get past a regex: dynamic SQL built from
pieces, a procedure that writes, SQL that a script builds and pipes in, a linked server. Nothing gets past a
permission the login does not have. Run Claude with a login that can only read, and use this as the second layer.

## What it blocks

**Everywhere, the copy included:**

- `SHUTDOWN`, starting or stopping SQL Server services, `KILL` and `Stop-DbaProcess`
- `RECONFIGURE`, `sp_configure` with a value (reading it is fine), and dbatools commands that change settings
- `xp_cmdshell` and `!!` in a script
- `DBCC SHRINK*`, `WRITEPAGE`, `TRACEON` and `TRACEOFF`, and clearing caches (`DBCC FREEPROCCACHE` and friends)
- `BACKUP` and `RESTORE`
- `GRANT`, `REVOKE` and `DENY`, and creating, altering or dropping logins, users, roles, servers, databases,
  credentials, endpoints and availability groups
- connecting as `sa`, however it is spelled

**Only on the copy (blocked on every other server):**

- `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `TRUNCATE`, `CREATE`, `ALTER`, `DROP` and `SELECT INTO`
- `sp_recompile`, `sp_updatestats`, `sp_rename`, plan guides, and Query Store changes
- dbatools commands that change things (`Get-`, `Test-`, `Find-` and similar read-only ones are fine anywhere)

**Fine anywhere:** reads, and anything that only touches temp tables and table variables.

Each `sqlcmd` (or `Invoke-Sqlcmd`, or dbatools command) in a command needs its own server. One with no server goes
to whatever the default is, so it counts as not the copy. The hook reads the `.sql` files those commands point at
(`-i`, `-InputFile`, `-File`, `<`) and the `:r` files inside them. If it cannot read one, it blocks, unless the same
command writes that file from text in the command. It follows `:connect` too.

## What it does not look at

- Python or PowerShell code that opens its own connection (`pyodbc`, `SqlConnection`), `bcp in`, and anything else
  that is not on the list above. The login is the lock.
- What SQL Server does with the text after it arrives: an `UPDATE` built in a variable, a `DROP` split in two
  strings, or `DISABLE TRIGGER`, which no rule looks for.
- It does not strip strings or comments first. A comment that says `DROP` gets blocked, and so does
  `LIKE N'%UPDATE dbo.Users%'`. Stripping is how you get fooled by quotes. Rewrite the search
  (`LIKE N'%UPDATE%dbo.Users%'` gets through) or run that one yourself.

## Name the copy

Out of the box no server counts as the copy, so writes are blocked on every server. That is the safe default. When a
write is blocked, the message says how to name a copy. There are two ways, and the project file wins.

**1. A project file (recommended, it can be committed).** Create `.claude/sqlserver-write-guard.json` in the
project directory:

```json
{ "copy_servers": ["DEV-SQL01"] }
```

The project directory is `CLAUDE_PROJECT_DIR`, or the working directory when that is not set. If the file exists it
decides, even when the list is empty. An empty list means writes are blocked on every server. A file that cannot be
read counts as an empty list, and the block message says so.

**2. The plugin setting `copy_servers`.** It is used only when the project has no file. Set it with
`/plugin configure sqlserver-write-guard@erikdarling`. Claude Code does not show that dialog for
`--plugin-dir` or `claude plugin install`, so use the command in a session. It can hold several names.

Names compare the way the hook compares the servers in a command: case does not matter, a port (`tcp:DEV-SQL01,1433`)
and an instance (`DEV-SQL01\INST1`) are dropped, so both count as `DEV-SQL01`.

## Python requirement

The hook is a Python 3.7 or newer script. Hook commands run through a shell, which is Git Bash on Windows (and
macOS and Linux use `sh`), so on Windows install Git for Windows. A Windows machine with PowerShell only is not
supported by this version.

Claude Code runs a hook that cannot start (no Python) as a non-blocking error, which would leave the guard off
without a word. Two things cover that:

- The hook command tries `python3` first, then `python`. macOS has no `python` by default, and Windows may have only
  the Microsoft Store stub for one of them, so it falls back when the first one does not run.
- A `SessionStart` hook checks that one of them runs and is 3.7 or newer. If neither does, it shows a warning to you
  and tells Claude that SQL writes are not being checked.

To see it is live in a session, ask Claude to run `echo sqlcmd RECONFIGURE`. The hook blocks it. If it prints, the
hook is not running. If the hook itself hits an error on a command, it blocks that command.

## Permission rules

A plugin cannot ship permission rules. The plugin manifest and layout have no place for them, so put them in the
project's `.claude/settings.json`. The hook is the second layer on top of these. An example, with generic names:

```json
{
  "permissions": {
    "allow": [
      "Bash(sqlcmd -S DEV-SQL01 *)",
      "PowerShell(sqlcmd -S DEV-SQL01 *)"
    ],
    "ask": [
      "Bash(sqlcmd -S PROD-SQL01 *)",
      "PowerShell(sqlcmd -S PROD-SQL01 *)"
    ],
    "deny": [
      "Bash(* -U sa)",
      "Bash(* -U sa *)",
      "PowerShell(* -U sa)",
      "PowerShell(* -U sa *)",
      "Bash(*DBCC FREEPROCCACHE*)",
      "Bash(*DBCC DROPCLEANBUFFERS*)",
      "PowerShell(*DBCC FREEPROCCACHE*)",
      "PowerShell(*DBCC DROPCLEANBUFFERS*)",
      "Bash(*sp_configure*)",
      "PowerShell(*sp_configure*)",
      "Bash(*SHUTDOWN*)",
      "PowerShell(*SHUTDOWN*)"
    ]
  }
}
```

## Tests

`tests/test_sqlserver_write_guard.py` in the repository feeds each case to the hook as JSON on stdin, the way Claude
Code does. It covers every rule above, where the copy servers come from, and the hook commands in `hooks/hooks.json`.
Run it with `python tests/test_sqlserver_write_guard.py`. Run it again after any change to the hook, and add a case
every time the hook gets one wrong.
