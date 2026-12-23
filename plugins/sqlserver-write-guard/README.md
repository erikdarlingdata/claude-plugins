# sqlserver-write-guard

A hook that stops Claude Code from running SQL that writes or changes settings, unless the command is aimed at a
copy server you name. It checks `sqlcmd`, `osql`, `Invoke-Sqlcmd`, dbatools commands, MCP tools that take a
SQL query, and PowerShell or Python code that connects through a driver (SqlClient, ODBC, pyodbc). It comes from
Erik Darling's AI for Database Teams course.

```
/plugin install sqlserver-write-guard@erikdarling
```

It is a seatbelt. The login is the lock. A clever enough command can get past a regex: dynamic SQL built from
pieces, a procedure that writes, SQL that a script builds and pipes in, a linked server. Nothing gets past a
permission the login does not have. Run Claude with a login that can only read, and use this as the second layer.

## What it blocks

**Everywhere, the copy included:**

- `SHUTDOWN`, `Stop-DbaService`, `Start-DbaService` and `Restart-DbaService`, `KILL` and `Stop-DbaProcess`
- `RECONFIGURE`, `sp_configure` with a value (reading it is fine), and dbatools commands that change settings
- `xp_cmdshell` and `!!` in a script
- `DBCC SHRINK*`, `WRITEPAGE`, `TRACEON` and `TRACEOFF`
- `BACKUP` and `RESTORE`
- `GRANT`, `REVOKE` and `DENY`, and creating, altering or dropping logins, users, roles, servers, databases,
  credentials, endpoints and availability groups
- connecting as `sa`: `-U sa`, `User ID=sa`, `user='sa'` in Python, and `sa` in a SQLAlchemy URL

**Only on the copy (blocked on every other server):**

- `INSERT`, `UPDATE`, `DELETE`, `MERGE`, `TRUNCATE`, `CREATE`, `ALTER`, `DROP` and `SELECT INTO`
- `sp_recompile`, `sp_updatestats`, `sp_rename`, plan guides, and Query Store changes
- clearing caches (`DBCC FREEPROCCACHE`, `DROPCLEANBUFFERS`, `FREESYSTEMCACHE` and `FREESESSIONCACHE`, and
  `Clear-DbaPlanCache`), so a cold-cache test can run on the copy
- pandas `to_sql()`, unless it writes to a SQLite or DuckDB file, and .NET `SqlBulkCopy`
- dbatools commands that change things (`Get-`, `Test-`, `Find-` and similar read-only ones are fine anywhere)

**Fine anywhere:** reads, and creating, filling, changing and dropping temp tables and table variables. An index
or statistics on a temp table still counts as a write.

Each `sqlcmd` (or `Invoke-Sqlcmd`, or dbatools command) in a command needs its own server. One with no server goes
to whatever the default is, so it counts as not the copy. The hook reads the `.sql` files those commands point at
(`-i`, `-InputFile`, `-File`, `<`) and the `:r` files inside them. If it cannot read one, it blocks, unless the same
command writes that file from text in the command. It follows `:connect` too.

SQL can also reach those commands from a file in another way, and the hook reads that file too:

- `-Q "$(cat q.sql)"`, `-Q "$(<q.sql)"`, and `-Query (Get-Content q.sql -Raw)`
- `cat q.sql | sqlcmd`, also with `sed`, `head`, `tail`, `grep` or `awk` in between, and `docker exec -i ... sqlcmd`
- a variable that the same command fills from a file: `q=$(cat q.sql); sqlcmd -Q "$q"`

It works out `*.sql` and a file name in a variable (`for f in *.sql`) when the command says what they are. When it can't
read one of these files, it blocks, unless every server is the copy. That happens with `for f in $(ls *.sql)`, with
`foreach` over `Get-ChildItem`, and with a function that runs `cat "$1"`. Name each file with `-i` instead.

## A shell script that runs sqlcmd

`bash run.sh -i q.sql`, `./run.sh q.sql` and `./run.sh "UPDATE ..."` send what you give them to the server that the
script names. When a script has `sqlcmd` in it, the hook checks the `.sql` files and the text that the command gives
it. The servers are each `-S` in the script and the `-S` that the command gives the script. A server in a variable
(`-S "$SERVER"`) counts as not the copy. To write to the copy through a script, write the name of the copy in the
script, or list the script in `copy_scripts` (see [Name the copy](#name-the-copy)).

In `tools/perflock run.sh q.sql`, the hook looks for `run.sh` in the current folder, then next to `perflock`, then on
the path.

## Code that opens its own connection

It also checks PowerShell and Python code that connects through a driver: `System.Data.SqlClient`,
`Microsoft.Data.SqlClient`, ODBC and OLE DB in PowerShell, and `pyodbc`, `pymssql`, `mssql_python` and SQLAlchemy
(`mssql+pyodbc://`, `mssql://`) in Python. It checks that code when it's written in the command, and when the command
runs a `.ps1` or `.py` file (`python x.py`, `uv run x.py`, `pwsh -File x.ps1`, `& .\x.ps1`). A command that only names
a file (`cat x.py`, `git diff x.py`) doesn't make it read the file. It looks for the file in the current folder and in every folder the command changes to (`cd sub`,
`uv run --directory sub`).

- Each connection string is one call, and its `Server=` (or `Data Source=`, `Address=`) is that call's server.
- A server that isn't written out counts as not the copy, the same as a `sqlcmd` with no `-S`. That includes a
  connection string builder, an f-string, and a server that is a function parameter. It also includes a written-out
  string that is only one of two choices, such as `os.environ.get('CS', 'Server=DEV-SQL01')`. A default value of a
  parameter isn't checked this way: see the last section.
- The one exception is a PowerShell variable whose every value in the command is written out: `$s = 'DEV-SQL01'`,
  or `foreach ($s in 'DEV-SQL01', 'DEV-SQL02')`.
- Driver code with no connection string it can find counts as not the copy. So does each connection the code opens
  beyond the connection strings it can find, such as one whose string comes from a file. Connections that use the same
  variable count once, when the code sets that variable once and otherwise only passes it on. A SQLAlchemy engine
  counts once, where `create_engine()` makes it.
- A connection whose string comes from the environment, a file, the command line, an import, or a name the code never
  sets counts as not the copy, even when the code also has a copy's connection string.
- `\n` and `\t` in source code count as whitespace, and so does `` `n `` in PowerShell. In a file path they don't, unless
  a word such as `UPDATE` comes right after.

## What it does not look at

- `bcp in`, and anything else that is not on the lists above. The login is the lock.
- The SQL that is inside a shell script, a batch file or a `.ps1` that runs `sqlcmd`, or a `.sql` file that the script
  names itself. The hook checks only what the command gives to a shell script, and skips a file that it can't read.
- SQL from a program that is not in the lists above, such as `python make_sql.py | sqlcmd` or `-Q "$(jq -r .sql x.json)"`.
- A file sent with `<` to a `sqlcmd` inside quotes: `docker exec -i c bash -c "sqlcmd ..." < q.sql`.
- A command that takes the hook more than 10 seconds to check. Claude Code then runs it.
- `create_engine()` with a URL that never says `mssql`, such as one that comes from the environment.
- A copy's connection string that is the default value of a parameter, when the caller passes a different one:
  `def run(cs='Server=DEV-SQL01')`, `param($cs = 'Server=DEV-SQL01')`, or `default=` in argparse.
- Which string goes with which connection. The hook counts them, and leaves out a string in a comment or in a variable
  the code never uses again.
- A script file it can't read when the command runs it, such as one the command itself creates first.
- Code in other languages, such as a Node script that uses `mssql`.
- A module that a script imports or dot-sources. When the driver code is only in `db.py` and the script runs
  `import db`, nothing is checked.
- Stopping or starting a SQL Server service any other way, such as `net stop` or `Stop-Service`.
- What SQL Server does with the text after it arrives: an `UPDATE` built in a variable, a `DROP` split in two
  strings, or `DISABLE TRIGGER`, which no rule looks for.
- It does not strip strings or comments first. A comment that says `DROP` gets blocked, and so does
  `LIKE N'%UPDATE dbo.Users%'`. Stripping is how you get fooled by quotes. Rewrite the search
  (`LIKE N'%UPDATE%dbo.Users%'` gets through) or run that one yourself.
  There are two exceptions:
  - The word `into` counts only when the same command or script also has `SELECT`, `INSERT`, `MERGE` or `OUTPUT` in it,
    so a script whose comment says "into a cell" runs.
  - In Bash, text that `echo`, `printf` or `cat <<EOF` writes to a `.md` or `.txt` file isn't checked when nothing else
    in the command could run it, so a note about `sqlcmd` gets through. The same goes for `python3 - <<'EOF'` code that
    edits such a file, when it imports only common modules and starts no program.

## Name the copy

Out of the box no server counts as the copy, so writes are blocked on every server. That is the safe default. When a
write is blocked, the message tells Claude that only a person names the copy, and Claude should not edit the file or the
setting itself. You name it, one of two ways, and the project file wins.

Write the name the way your commands write it. `DEV-SQL01` does not cover `DEV-SQL01.corp.example.com`, so list the full
name too when your scripts use it. The port and `tcp:` don't matter.

**1. A project file (recommended, it can be committed).** Create `.claude/sqlserver-write-guard.json` in the
project directory:

```json
{ "copy_servers": ["DEV-SQL01"] }
```

Save the file as UTF-8. In Windows PowerShell, `>` writes UTF-16, and the hook cannot read that.

The project directory is `CLAUDE_PROJECT_DIR`, or the working directory when that is not set. If the file exists it
decides, even when the list is empty. An empty list means writes are blocked on every server. A file that cannot be
read counts as an empty list, and the block message says so. The project file overrides your own plugin setting, so
read it when you clone a repository, the same as its `.claude/settings.json`.

**2. The plugin setting `copy_servers`.** It is used only when the project has no file. Set it with
`/plugin configure sqlserver-write-guard@erikdarling`. Claude Code does not show that dialog for
`--plugin-dir` or `claude plugin install`, so use the command in a session. It is one string of names separated by
commas, such as `DEV-SQL01,DEV-SQL02`.

Each name must be a bare host name, and case does not matter. The hook compares host names only: in a command, a port
(`tcp:DEV-SQL01,1433`) and an instance (`DEV-SQL01\INST1`) are dropped, so both count as `DEV-SQL01`. So every
instance and port on a named host counts as the copy. A copy that is one instance on a host with a production instance
cannot be told apart from it. For `localhost`, every port counts, including a tunnel to a production server. A name
with an instance (`SQL01\DEV`), a `tcp:` prefix, an empty host, or anything that is not a string makes the whole list
invalid. So does a port (`DEV-SQL01,1433`). In the project file that entry is refused as written. In the setting, which
is split on commas, it reads as the names `DEV-SQL01` and `1433`, and a name of only digits is refused as a port, since
Windows allows no computer name of only digits. Writes are then blocked on every server, and the block message names
the entry.

### Scripts that only connect to the copy

A script can take its server from a settings file, and the hook doesn't read that file because it often holds a
password. Such a script is blocked for writes, even on the copy. If it only ever connects to the copy, list it:

```json
{ "copy_servers": ["DEV-SQL01"], "copy_scripts": ["tools/run_copy.sh", "~/harness/ab.sh"] }
```

A relative path starts from the project directory. The plugin setting `copy_scripts` takes full paths, separated by
commas, and is used only when the project has no file.

A listed script is still checked when its server is written out, comes from its arguments, or is set by the command
(`SERVER=PROD-SQL01 ./run_copy.sh u.sql`). What is never allowed stays blocked. The hook can't tell when a settings
file or a listed script changes, so only list one that Claude has no reason to edit.

## Python requirement

The hook is a Python 3.7 or newer script. Hook commands run through a shell, which is Git Bash on Windows (and
macOS and Linux use `sh`), so on Windows install Git for Windows. A Windows machine with PowerShell only is not
supported by this version. On such a machine the guard does not run, and nothing warns you, because the warning is
a hook command too. Use the live check below to see whether it is running.

Claude Code runs a hook that cannot start (no Python) as a non-blocking error, which would leave the guard off
without a word. Two things cover that:

- The hook command first runs `python` with a test that it is 3.7 or newer, and discards its output. If that passes it
  runs the hook with `python`, and if not it runs it with `python3`. macOS has no `python` by default, Windows may have
  only the Microsoft Store stub for one of them, and an old `python` may sit beside a newer `python3`, so it falls back
  when `python` does not run or is too old, wherever the stub prints its text. `python` goes first because the Store
  `python3` alias is slow to start on Windows.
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
