#!/usr/bin/env python3
"""
Tests for the sqlserver-write-guard hook.

    python tests/test_sqlserver_write_guard.py

Standard library only. Nothing here connects to a server. Each case is fed to
the hook the way Claude Code does it (JSON on stdin) with a temporary project
directory that holds .claude/sqlserver-write-guard.json, and the hook's answer
is checked: allow (no output) or deny (a permissionDecision JSON).

Three groups:
  HookCases        the rule cases, one test per case
  CopyServerConfig where the copy servers come from: project file, plugin setting
  Wiring           hooks.json is valid, and its commands run the hook for real
                   (needs bash, so it skips where bash isn't there)

The names DEV-SQL01 and PROD-SQL01 are stand-ins. DEV-SQL01 is the copy.
"""

import atexit
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest

REPO = pathlib.Path(__file__).resolve().parent.parent
PLUGIN = REPO / "plugins" / "sqlserver-write-guard"
HOOK = PLUGIN / "hooks" / "block_sql_writes.py"
HOOKS_JSON = PLUGIN / "hooks" / "hooks.json"

C = "DEV-SQL01"
P = "PROD-SQL01"

# A project directory whose project file names the copy. Every rule case runs here.
PROJECT = tempfile.mkdtemp(prefix="guardproject_")
os.makedirs(os.path.join(PROJECT, ".claude"))
with open(os.path.join(PROJECT, ".claude", "sqlserver-write-guard.json"), "w", encoding="utf-8") as _f:
    json.dump({"copy_servers": [C]}, _f)
atexit.register(shutil.rmtree, PROJECT, True)

# Files for the cases that point the hook at .sql files.
T = tempfile.mkdtemp(prefix="hooktest_").replace("\\", "/")
TG = re.sub(r"^([A-Za-z]):", lambda m: "/" + m.group(1).lower(), T) if os.name == "nt" else T
TMP_NAME = f"hooktest_{os.getpid()}"
# The /tmp cases name /tmp itself. On macOS gettempdir() is $TMPDIR, not /tmp.
TMP_DIR = tempfile.gettempdir() if os.name == "nt" else "/tmp"
files = {
    f"{T}/read.sql": "SELECT TOP (10)\n    r.session_id\nFROM sys.dm_exec_requests AS r;\n",
    f"{T}/drop.sql": "DROP TABLE dbo.Users;\n",
    f"{T}/shutdown.sql": "SHUTDOWN;\n",
    f"{T}/inc_read.sql": f":r {T}/read.sql\nSELECT 1;\n",
    f"{T}/inc_drop.sql": "SELECT 1;\n:r drop.sql\n",
    f"{T}/inc_missing.sql": ":r nowhere.sql\n",
    f"{T}/connect_prod.sql": f":connect {P}\nCREATE INDEX r ON dbo.Users (Reputation);\n",
    f"{T}/bang.sql": "!! dir\n",
    f"{T}/index.sql": "CREATE INDEX r ON dbo.Users (Reputation);\n",
    f"{T}/sub/rel.sql": "SELECT 1;\n",
    f"{T}/sub/rel_drop.sql": "DROP TABLE dbo.Users;\n",
    # Scripts that open their own connection.
    f"{T}/upd_prod.ps1": (f'$cn = New-Object System.Data.SqlClient.SqlConnection "Server={P};Integrated Security=SSPI"\n'
                          '$cn.Open(); $cmd = $cn.CreateCommand()\n'
                          '$cmd.CommandText = "UPDATE dbo.Users SET Reputation = 1;"; $cmd.ExecuteNonQuery()\n'),
    # "into" in a comment and a message, and no SELECT. $Query is a parameter.
    f"{T}/export.ps1": (f'param($Query)\n# Writes files instead of trying to cram them into a cell.\n'
                        f'$cn = New-Object System.Data.SqlClient.SqlConnection "Server={P};Integrated Security=SSPI"\n'
                        '$cn.Open(); $cmd = $cn.CreateCommand(); $cmd.CommandText = $Query\n'
                        '$files = $cmd.ExecuteReader() | Select-Object -First 5\n'
                        'Write-Output "$n values spilled into $($files.Count) files"\n'),
    f"{T}/upd_copy.ps1": (f'$cn = New-Object System.Data.SqlClient.SqlConnection "Server={C};Integrated Security=SSPI"\n'
                          '$cn.Open(); $cmd = $cn.CreateCommand()\n'
                          '$cmd.CommandText = "UPDATE dbo.Users SET Reputation = 1;"; $cmd.ExecuteNonQuery()\n'),
    f"{T}/del_prod.py": ("import pyodbc\n"
                         f"c = pyodbc.connect('DRIVER={{ODBC Driver 18 for SQL Server}};SERVER={P};Trusted_Connection=yes')\n"
                         "c.execute('DELETE FROM dbo.Users')\n"),
    f"{T}/a/b/c/deep.py": f"import pyodbc\nc = pyodbc.connect('SERVER={P}')\nc.execute('DELETE FROM dbo.Users')\n",
    f"{T}/sub/only.py": f"import pyodbc\nc = pyodbc.connect('SERVER={P}')\nc.execute('DELETE FROM dbo.Users')\n",
    f"{T}/sub/only.ps1": (f'$cn = New-Object System.Data.SqlClient.SqlConnection "Server={P}"\n$cn.Open()\n'
                          '$k.CommandText = "UPDATE dbo.Users SET Reputation = 1;"\n'),
    f"{T}/read_prod.py": ("import pyodbc\n"
                          f"c = pyodbc.connect('DRIVER={{ODBC Driver 18 for SQL Server}};SERVER={P};Trusted_Connection=yes')\n"
                          "print(c.execute('SELECT TOP (10) name FROM sys.databases').fetchall())\n"),
    f"{T}/del_from_import.py": ("from pyodbc import connect\n"
                                "c = connect(open('cs.txt').read())\n"
                                "c.execute('DELETE FROM dbo.Users')\n"),
    f"{T}/upd_hidden_prod.py": ("import pyodbc\n"
                                "prod = pyodbc.connect(open('cs.txt').read())\n"
                                f"copy = pyodbc.connect('DRIVER={{ODBC Driver 18 for SQL Server}};SERVER={C};Trusted_Connection=yes')\n"
                                "prod.execute('UPDATE dbo.Users SET Reputation = 1')\n"),
    f"{T}/upd_hidden_prod.ps1": ('$p = New-Object System.Data.SqlClient.SqlConnection (Get-Content cs.txt)\n'
                                 f'$c = New-Object System.Data.SqlClient.SqlConnection "Server={C};Integrated Security=SSPI"\n'
                                 '$p.Open(); $cmd = $p.CreateCommand()\n'
                                 '$cmd.CommandText = "UPDATE dbo.Users SET Reputation = 1;"; $cmd.ExecuteNonQuery()\n'),
    # Shell scripts that run sqlcmd, and files that reach sqlcmd without -i.
    f"{T}/env_server.sh": '#!/bin/bash\nsqlcmd.exe -S "$SRV" -d x "$@"\n',
    f"{T}/first_arg.sh": 'sqlcmd -S "$SRV" -i "$1"\n',
    f"{T}/copy_only.sh": f'sqlcmd -S {C} -i "$1"\n',
    f"{T}/passes_all.sh": 'sqlcmd "$@"\n',
    f"{T}/no_sql.sh": 'echo "$@"\n',
    f"{T}/password.txt": "hunter2\n",
    f"{T}/notes.md": "The script has DROP TABLE dbo.Users in it.\n",
    f"{TMP_DIR}/{TMP_NAME}_read.sql".replace("\\", "/"): "SELECT 1;\n",
    f"{TMP_DIR}/{TMP_NAME}_drop.sql".replace("\\", "/"): "DROP TABLE dbo.Users;\n",
}
for path, text in files.items():
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
os.makedirs(f"{T}/work", exist_ok=True)
with open(f"{T}/drop16.sql", "w", encoding="utf-16") as f:
    f.write("DROP TABLE dbo.Users;\n")

DMV = ("SELECT TOP (10) r.session_id, r.wait_type, t.text "
       "FROM sys.dm_exec_requests AS r "
       "CROSS APPLY sys.dm_exec_sql_text(r.sql_handle) AS t "
       "ORDER BY r.total_elapsed_time DESC;")

# (expected, what it checks, tool, command or MCP tool_input, reason must contain)
B, PS = "Bash", "PowerShell"
cases = [
    # Reads go anywhere.
    ("allow", "DMV read on prod", B, f'sqlcmd -S {P} -E -C -t 60 -d master -Q "{DMV}"', None),
    ("allow", "plan cache read on prod", B,
     f'sqlcmd -S {P} -E -C -Q "SELECT TOP (10) qs.total_worker_time, qp.query_plan '
     f'FROM sys.dm_exec_query_stats AS qs CROSS APPLY sys.dm_exec_query_plan(qs.plan_handle) AS qp '
     f'ORDER BY qs.total_worker_time DESC;"', None),
    ("allow", "Query Store read on prod", B,
     f'sqlcmd -S {P} -E -C -d StackOverflow2013 -Q "SELECT TOP (10) qsq.query_id '
     f'FROM sys.query_store_query AS qsq;"', None),
    ("allow", "sp_WhoIsActive on prod", B, f'sqlcmd -S {P} -E -C -Q "EXECUTE dbo.sp_WhoIsActive;"', None),
    ("allow", "index usage read (last_user_update is a column)", B,
     f'sqlcmd -S {P} -E -C -Q "SELECT ius.last_user_update, ius.user_updates '
     f'FROM sys.dm_db_index_usage_stats AS ius;"', None),
    ("allow", "SET LOCK_TIMEOUT before a read", B,
     f'sqlcmd -S {P} -E -C -Q "SET LOCK_TIMEOUT 5000; SELECT TOP (10) u.Id FROM dbo.Users AS u;"', None),
    ("allow", "osql read", B, f'osql -S {P} -E -Q "SELECT 1;"', None),
    ("allow", "not SQL at all", B, "git status && ls -la", None),
    ("allow", "grep for DROP TABLE, no sqlcmd", B, 'grep -rn "DROP TABLE" .', None),
    ("allow", "-u is Unicode output, not a login", B, f'sqlcmd -S {P} -E -C -u -Q "SELECT 1;"', None),
    ("allow", "output file and column separator", B,
     f'sqlcmd -S {P} -E -C -s "," -W -o work/out.txt -Q "SELECT 1;"', None),
    ("allow", "stderr to stdout, piped to head", B, f'sqlcmd -S {P} -E -C -Q "SELECT 1;" 2>&1 | head -50', None),
    ("allow", "Invoke-Sqlcmd read on prod", PS,
     f'Invoke-Sqlcmd -ServerInstance {P} -TrustServerCertificate -Query "{DMV}"', None),
    ("allow", "Invoke-DbaQuery read on prod", PS, f"Invoke-DbaQuery -SqlInstance {P} -Query 'SELECT 1;'", None),
    ("allow", "Get-DbaDatabase on prod", PS, f"Get-DbaDatabase -SqlInstance {P} | Select-Object Name", None),
    ("allow", "sqlcmd piped to Select-String", PS,
     f'sqlcmd -S {P} -E -C -Q "SELECT 1;" | Select-String -Pattern "1"', None),

    # sp_configure: reading is fine, changing never is.
    ("allow", "sp_configure, no arguments", B, f'sqlcmd -S {P} -E -C -Q "EXECUTE sys.sp_configure;"', None),
    ("allow", "sp_configure, one name", B,
     f"sqlcmd -S {P} -E -C -Q \"EXECUTE sys.sp_configure 'show advanced options';\"", None),
    ("allow", "sp_configure read, then -s \",\"", B,
     f"sqlcmd -S {P} -E -C -Q \"EXECUTE sys.sp_configure 'max degree of parallelism'\" -s \",\"", None),
    ("deny", "sp_configure with a value, on the copy", B,
     f"sqlcmd -S {C} -E -C -Q \"EXECUTE sys.sp_configure 'max server memory (MB)', 4096;\"", "never"),
    ("deny", "sp_configure with @configvalue", B,
     f"sqlcmd -S {C} -E -C -Q \"EXECUTE sys.sp_configure @configname = N'cost threshold for parallelism', "
     f"@configvalue = 50;\"", "never"),
    ("deny", "sp_configure from PowerShell, doubled quotes", PS,
     f"Invoke-Sqlcmd -ServerInstance {C} -Query 'EXECUTE sys.sp_configure ''max degree of parallelism'', 8;'",
     "never"),

    # Never, copy included.
    ("deny", "SHUTDOWN on the copy", B, f'sqlcmd -S {C} -E -C -Q "SHUTDOWN;"', "never"),
    ("deny", "KILL on the copy", B, f'sqlcmd -S {C} -E -C -Q "KILL 53;"', "killing"),
    ("deny", "KILL @spid", B, f'sqlcmd -S {C} -E -C -Q "DECLARE @spid integer = 53; KILL @spid;"', "killing"),
    ("deny", "RECONFIGURE", B, f'sqlcmd -S {C} -E -C -Q "RECONFIGURE;"', "never"),
    ("deny", "xp_cmdshell", B, f"sqlcmd -S {C} -E -C -Q \"EXECUTE xp_cmdshell 'dir';\"", "operating system"),
    ("deny", "DBCC SHRINKFILE on the copy", B, f'sqlcmd -S {C} -E -C -Q "DBCC SHRINKFILE (1, 100);"', "never"),
    ("deny", "BACKUP DATABASE on the copy", B,
     f"sqlcmd -S {C} -E -C -Q \"BACKUP DATABASE Sales_Copy TO DISK = N'x.bak';\"", "backup"),
    ("deny", "GRANT", B, f'sqlcmd -S {C} -E -C -Q "GRANT SELECT ON dbo.Users TO public;"', "permissions"),
    ("deny", "CREATE LOGIN", B,
     f"sqlcmd -S {C} -E -C -Q \"CREATE LOGIN x WITH PASSWORD = N'x';\"", "logins"),
    ("deny", "ALTER DATABASE", B,
     f'sqlcmd -S {C} -E -C -Q "ALTER DATABASE Sales_Copy SET RECOVERY SIMPLE;"', "databases"),
    ("deny", "sp_addsrvrolemember", B,
     f"sqlcmd -S {C} -E -C -Q \"EXECUTE sp_addsrvrolemember N'x', N'sysadmin';\"", "logins"),
    ("deny", "!! in a script runs a command", B, f"sqlcmd -S {C} -E -C -i {T}/bang.sql", "operating system"),

    # sa, however it's spelled.
    ("deny", "-U sa", B, f'sqlcmd -S {C} -U sa -P x -Q "SELECT 1;"', "sa"),
    ("deny", "-Usa", B, f'sqlcmd -S {C} -Usa -P x -Q "SELECT 1;"', "sa"),
    ("deny", "-username sa, lowercase", PS,
     f"Invoke-Sqlcmd -ServerInstance {C} -username sa -Password x -Query 'SELECT 1;'", "sa"),
    ("deny", "User ID=sa in a connection string", PS,
     f"Invoke-Sqlcmd -ConnectionString 'Server={C};User ID=sa;Password=x' -Query 'SELECT 1;'", "sa"),

    # Writes: the copy yes, prod no.
    ("deny", "DROP TABLE on prod", B,
     f'sqlcmd -S {P} -d StackOverflow2013 -Q "DROP TABLE dbo.Users"', "CREATE, ALTER, or DROP"),
    ("allow", "CREATE INDEX on the copy", B,
     f'sqlcmd -S {C} -d StackOverflow2013 -Q "CREATE INDEX r ON dbo.Users (Reputation)"', None),
    ("allow", "SELECT 1 on prod", B, f'sqlcmd -S {P} -Q "SELECT 1"', None),
    ("deny", "INSERT on prod", B, f'sqlcmd -S {P} -E -C -Q "INSERT INTO dbo.Users (Id) VALUES (1);"', "INSERT"),
    ("deny", "UPDATE on prod", B, f'sqlcmd -S {P} -E -C -Q "UPDATE dbo.Users SET Reputation = 1;"', "UPDATE"),
    ("deny", "DELETE on prod", B, f'sqlcmd -S {P} -E -C -Q "DELETE FROM dbo.Users;"', "DELETE"),
    ("deny", "MERGE on prod", B,
     f'sqlcmd -S {P} -E -C -Q "MERGE dbo.Users AS u USING #x AS x ON x.Id = u.Id '
     f'WHEN MATCHED THEN DELETE;"', None),
    ("deny", "TRUNCATE on prod", B, f'sqlcmd -S {P} -E -C -Q "TRUNCATE TABLE dbo.Votes;"', "TRUNCATE"),
    ("deny", "SELECT INTO a real table on prod", B,
     f'sqlcmd -S {P} -E -C -Q "SELECT u.* INTO dbo.UsersCopy FROM dbo.Users AS u;"', "SELECT INTO"),
    ("deny", "UPDATE STATISTICS on prod", B,
     f'sqlcmd -S {P} -E -C -Q "UPDATE STATISTICS dbo.Users;"', "UPDATE"),
    ("deny", "sp_recompile on prod", B, f"sqlcmd -S {P} -E -C -Q \"EXECUTE sp_recompile N'dbo.x';\"", None),
    ("allow", "sp_recompile on the copy", B, f"sqlcmd -S {C} -E -C -Q \"EXECUTE sp_recompile N'dbo.x';\"", None),
    ("deny", "forcing a Query Store plan on prod", B,
     f'sqlcmd -S {P} -E -C -Q "EXECUTE sp_query_store_force_plan 1, 1;"', "Query Store"),
    ("allow", "DBCC FREEPROCCACHE on the copy", B, f'sqlcmd -S {C} -E -C -Q "DBCC FREEPROCCACHE;"', None),
    ("allow", "lowercase dbcc dropcleanbuffers on the copy", B,
     f'sqlcmd -S {C} -E -C -Q "dbcc dropcleanbuffers;"', None),
    ("allow", "Clear-DbaPlanCache on the copy", PS, f"Clear-DbaPlanCache -SqlInstance {C} -Threshold 100", None),
    ("deny", "DBCC FREEPROCCACHE on prod", B, f'sqlcmd -S {P} -E -C -Q "DBCC FREEPROCCACHE;"', "cache"),
    ("deny", "one plan_handle out of the cache on prod", B,
     f'sqlcmd -S {P} -E -C -Q "DBCC FREEPROCCACHE (0x06000500C4C5A8);"', "cache"),
    ("deny", "lowercase dbcc dropcleanbuffers on prod", B, f'sqlcmd -S {P} -E -C -Q "dbcc dropcleanbuffers;"', "cache"),
    ("deny", "DBCC FREESYSTEMCACHE with no server", B, f"sqlcmd -E -C -Q \"DBCC FREESYSTEMCACHE ('ALL');\"", "cache"),
    ("deny", "Clear-DbaPlanCache on prod", PS, f"Clear-DbaPlanCache -SqlInstance {P} -Threshold 100", "cache"),
    ("deny", "DBCC FREEPROCCACHE on the copy and prod", B,
     f'sqlcmd -S {C} -E -C -Q "DBCC FREEPROCCACHE;" && sqlcmd -S {P} -E -C -Q "DBCC FREEPROCCACHE;"', "cache"),
    ("deny", "INSERT INTO, newline, real table", B,
     f'sqlcmd -S {P} -E -C -Q "INSERT INTO\n    dbo.Users (Id) VALUES (1);"', None),
    ("deny", "INSERT  INTO, two spaces, real table", B,
     f'sqlcmd -S {P} -E -C -Q "INSERT  INTO dbo.Users (Id) VALUES (1);"', None),

    # Temp tables and table variables go anywhere, however they're spaced.
    ("allow", "INSERT INTO, newline, #temp", B,
     f'sqlcmd -S {P} -E -C -Q "CREATE TABLE #t (id integer); INSERT INTO\n    #t (id) VALUES (1);"', None),
    ("allow", "INSERT  INTO #temp, two spaces", B,
     f'sqlcmd -S {P} -E -C -Q "CREATE TABLE #t (id integer); INSERT  INTO #t (id) VALUES (1);"', None),
    ("allow", "UPDATE, newline, #temp", B,
     f'sqlcmd -S {P} -E -C -Q "CREATE TABLE #t (id integer); UPDATE\n    #t SET id = 2;"', None),
    ("allow", "SELECT INTO, newline, #temp", B,
     f'sqlcmd -S {P} -E -C -Q "SELECT TOP (10) u.Id INTO\n    #t FROM dbo.Users AS u;"', None),
    ("allow", "DELETE @table variable", B,
     f'sqlcmd -S {P} -E -C -Q "DECLARE @t table (id integer); INSERT @t (id) VALUES (1); DELETE @t;"', None),
    ("allow", "TRUNCATE and DROP IF EXISTS on #temp", B,
     f'sqlcmd -S {P} -E -C -Q "TRUNCATE TABLE #t; DROP TABLE IF EXISTS\n    #t;"', None),
    ("allow", "MERGE JOIN hint and MERGE #temp", B,
     f'sqlcmd -S {P} -E -C -Q "MERGE #t AS t USING #s AS s ON s.id = t.id WHEN MATCHED THEN DELETE; '
     f'SELECT 1 OPTION (MERGE JOIN);"', None),

    # Which server: every sqlcmd needs its own -S, and they all have to be the copy.
    ("deny", "no server at all", B, 'sqlcmd -E -C -Q "CREATE INDEX r ON dbo.Users (Reputation);"', None),
    ("deny", "second sqlcmd has no -S", B,
     f'sqlcmd -S {C} -E -C -Q "SELECT 1;" && sqlcmd -E -C -Q "DELETE FROM dbo.Users;"', "DELETE"),
    ("deny", "one call on the copy, one on prod", B,
     f'sqlcmd -S {P} -E -C -Q "SELECT 1;" ; sqlcmd -S {C} -E -C -Q "CREATE INDEX r ON dbo.Users (Reputation);"',
     None),
    ("allow", "-S with no space", B, f'sqlcmd -S{C} -E -C -Q "CREATE INDEX r ON dbo.Users (Reputation);"', None),
    ("allow", "tcp: and a port", B,
     f'sqlcmd -S tcp:{C},1433 -E -C -Q "CREATE INDEX r ON dbo.Users (Reputation);"', None),
    ("allow", "named instance, lowercase", B,
     f'sqlcmd -S "{C.lower()}\\INST1" -E -C -Q "CREATE INDEX r ON dbo.Users (Reputation);"', None),
    ("deny", ":connect to prod inside a script", B, f"sqlcmd -S {C} -E -C -i {T}/connect_prod.sql", None),
    ("deny", "second sqlcmd in the background, no -S", B,
     f'sqlcmd -S {C} -E -C -Q "SELECT 1;" & sqlcmd -E -C -Q "DELETE FROM dbo.Users;"', "DELETE"),
    ("allow", "call operator and a full path to sqlcmd.exe", PS,
     f'& "C:\\Program Files\\Microsoft SQL Server\\Client SDK\\ODBC\\180\\Tools\\Binn\\SQLCMD.EXE" -S {C} -E -C '
     f'-Q "CREATE INDEX r ON dbo.Users (Reputation);"', None),
    ("deny", "-SqlInstance with the copy and prod", PS,
     f"Invoke-DbaQuery -SqlInstance {C}, {P} -Query 'CREATE INDEX r ON dbo.Users (Reputation);'", None),
    ("allow", "escaped double quotes inside -Q", B,
     f'sqlcmd -S {P} -E -C -Q "SELECT \\"x\\" = 1;"', None),
    ("allow", "Windows line endings", B, f'sqlcmd -S {P} -E -C -Q "SELECT 1;"\r\necho done\r\n', None),
    ("allow", "Invoke-Sqlcmd CREATE INDEX on the copy", PS,
     f"Invoke-Sqlcmd -ServerInstance {C} -Query 'CREATE INDEX r ON dbo.Users (Reputation);'", None),
    ("allow", "-ServerInstance:copy", PS,
     f"Invoke-Sqlcmd -ServerInstance:{C} -Query 'CREATE INDEX r ON dbo.Users (Reputation);'", None),
    ("deny", "Invoke-Sqlcmd UPDATE on prod", PS,
     f"Invoke-Sqlcmd -ServerInstance {P} -Query 'UPDATE dbo.Users SET Reputation = 1;'", "UPDATE"),
    ("deny", "Invoke-Sqlcmd2 DELETE on prod", PS,
     f"Invoke-Sqlcmd2 -ServerInstance {P} -Query 'DELETE FROM dbo.Users;'", "DELETE"),
    ("deny", "Invoke-DbaQuery DROP on prod", PS,
     f"Invoke-DbaQuery -SqlInstance {P} -Query 'DROP TABLE dbo.Users;'", None),
    ("allow", "powershell -Command from Bash, on the copy", B,
     f"powershell -Command \"Invoke-Sqlcmd -ServerInstance {C} -Query 'CREATE INDEX r ON dbo.Users (Reputation);'\"",
     None),
    ("deny", "bash -c, DELETE on prod", B,
     f"bash -c \"sqlcmd -S {P} -E -C -Q 'DELETE FROM dbo.Users;'\"", "DELETE"),
    ("deny", "live check: echo sqlcmd RECONFIGURE", B, "echo sqlcmd RECONFIGURE", "never"),

    # dbatools.
    ("deny", "Remove-DbaDatabase on the copy", PS, f"Remove-DbaDatabase -SqlInstance {C} -Database x -Confirm:$false",
     "never"),
    ("deny", "Set-DbaSpConfigure on the copy", PS,
     f"Set-DbaSpConfigure -SqlInstance {C} -Name MaxDegreeOfParallelism -Value 8", "never"),
    ("deny", "Stop-DbaProcess on the copy", PS, f"Stop-DbaProcess -SqlInstance {C} -Spid 55", "killing"),
    ("deny", "Get-DbaDatabase piped to Remove-DbaDatabase", PS,
     f"Get-DbaDatabase -SqlInstance {C} -Database x | Remove-DbaDatabase", "never"),
    ("deny", "Install-DbaWhoIsActive on prod", PS, f"Install-DbaWhoIsActive -SqlInstance {P} -Database master",
     "dbatools"),
    ("allow", "Install-DbaWhoIsActive on the copy", PS, f"Install-DbaWhoIsActive -SqlInstance {C} -Database master",
     None),

    # -i only counts inside the sqlcmd call.
    ("allow", "sqlcmd piped to grep -i", B, f'sqlcmd -S {P} -E -C -Q "{DMV}" | grep -i stack', None),
    ("allow", "sed -i before sqlcmd", B,
     f"sed -i 's/a/b/' notes.txt && sqlcmd -S {P} -E -C -Q \"SELECT 1;\"", None),
    ("allow", "grep -i sqlcmd in a file", B, "grep -i sqlcmd notes.md", None),

    # Files it reads.
    ("allow", "-i read-only file", B, f"sqlcmd -S {P} -E -C -i {T}/read.sql", None),
    ("deny", "-i file with DROP, on prod", B, f"sqlcmd -S {P} -E -C -i {T}/drop.sql", "CREATE, ALTER, or DROP"),
    ("allow", "-i file with DROP, on the copy", B, f"sqlcmd -S {C} -E -C -i {T}/drop.sql", None),
    ("deny", "-i file with SHUTDOWN, on the copy", B, f"sqlcmd -S {C} -E -C -i {T}/shutdown.sql", "never"),
    ("deny", "-ifile with no space", B, f"sqlcmd -S {P} -E -C -i{T}/drop.sql", None),
    ("allow", "-ifile with no space, read-only", B, f"sqlcmd -S {P} -E -C -i{T}/read.sql", None),
    ("deny", "two files with a comma", B, f"sqlcmd -S {P} -E -C -i {T}/read.sql,{T}/drop.sql", None),
    ("deny", "< redirect, DROP", B, f"sqlcmd -S {P} -E -C < {T}/drop.sql", None),
    ("allow", "< redirect, read-only", B, f"sqlcmd -S {P} -E -C < {T}/read.sql", None),
    ("deny", "Invoke-Sqlcmd -InputFile, DROP", PS,
     f"Invoke-Sqlcmd -ServerInstance {P} -InputFile '{T}/drop.sql'", None),
    ("deny", "Invoke-DbaQuery -File, DROP", PS, f"Invoke-DbaQuery -SqlInstance {P} -File '{T}/drop.sql'", None),
    ("allow", ":r include, read-only", B, f"sqlcmd -S {P} -E -C -i {T}/inc_read.sql", None),
    ("deny", ":r include with DROP", B, f"sqlcmd -S {P} -E -C -i {T}/inc_drop.sql", None),
    ("deny", ":r include that isn't there", B, f"sqlcmd -S {P} -E -C -i {T}/inc_missing.sql", "couldn't read"),
    ("deny", "-i file that isn't there", B, f"sqlcmd -S {P} -E -C -i {T}/nowhere.sql", "couldn't read"),
    ("allow", "relative path, against cwd", B, f"sqlcmd -S {P} -E -C -i read.sql", None),
    ("allow", "relative path after cd", B, f"cd sub && sqlcmd -S {P} -E -C -i rel.sql", None),
    ("deny", "relative path after cd, DROP", B, f"cd sub && sqlcmd -S {P} -E -C -i rel_drop.sql", None),
    ("allow", "Git Bash /c/ path", B, f"sqlcmd -S {P} -E -C -i {TG}/read.sql", None),
    ("deny", "Git Bash /c/ path, DROP", B, f"sqlcmd -S {P} -E -C -i {TG}/drop.sql", "CREATE, ALTER, or DROP"),
    ("allow", "Git Bash cd /c/ then relative", B, f"cd {TG}/sub && sqlcmd -S {P} -E -C -i rel.sql", None),
    ("allow", "/tmp path", B, f"sqlcmd -S {P} -E -C -i /tmp/{TMP_NAME}_read.sql", None),
    ("deny", "/tmp path, DROP", B, f"sqlcmd -S {P} -E -C -i /tmp/{TMP_NAME}_drop.sql", "CREATE, ALTER, or DROP"),

    # The command writes the file, then runs it. The SQL is in the command.
    ("allow", "heredoc, then -i, read-only", B,
     "cat > work/q1.sql <<'EOF'\nSELECT TOP (10)\n    r.session_id\nFROM sys.dm_exec_requests AS r;\nEOF\n"
     f"sqlcmd -S {P} -E -C -t 60 -i work/q1.sql", None),
    ("allow", "heredoc, &&, then -i", B,
     f"cat <<'EOF' > work/q2.sql && sqlcmd -S {P} -E -C -i work/q2.sql\nSELECT 1;\nEOF", None),
    ("deny", "heredoc with DROP, on prod", B,
     f"cat > work/q3.sql <<'EOF'\nDROP TABLE dbo.Users;\nEOF\nsqlcmd -S {P} -E -C -i work/q3.sql", None),
    ("allow", "heredoc with DROP, on the copy", B,
     f"cat > work/q4.sql <<'EOF'\nDROP TABLE dbo.Users;\nEOF\nsqlcmd -S {C} -E -C -i work/q4.sql", None),
    ("deny", "heredoc with SHUTDOWN, on the copy", B,
     f"cat > work/q5.sql <<'EOF'\nSHUTDOWN;\nEOF\nsqlcmd -S {C} -E -C -i work/q5.sql", "never"),
    ("allow", "echo > file, then -i", B,
     f'echo "SELECT 1;" > work/q6.sql && sqlcmd -S {P} -E -C -i work/q6.sql', None),
    ("allow", "here-string | Set-Content, then -i", PS,
     f"@'\nSELECT 1;\n'@ | Set-Content -Path work/q7.sql; sqlcmd -S {P} -E -C -i work/q7.sql", None),
    ("allow", "Set-Content -Value, then -InputFile", PS,
     f"Set-Content -Path work/q8.sql -Value 'SELECT 1;'; Invoke-Sqlcmd -ServerInstance {P} -InputFile work/q8.sql",
     None),
    ("deny", "cat another file > file, then -i", B,
     f"cat {T}/drop.sql > work/q9.sql && sqlcmd -S {P} -E -C -i work/q9.sql", "couldn't read"),
    ("deny", "echo $(cat another file) > file, then -i", B,
     f'echo "$(cat {T}/drop.sql)" > work/q10.sql && sqlcmd -S {P} -E -C -i work/q10.sql', "couldn't read"),
    ("deny", "Get-Content | Set-Content, then -i", PS,
     f"Get-Content {T}/drop.sql | Set-Content work/q11.sql; sqlcmd -S {P} -E -C -i work/q11.sql",
     "couldn't read"),

    # MCP tools.
    ("deny", "MCP DELETE on prod", "mcp__some-sql__run_query", {"query": "DELETE FROM dbo.Users;", "server": P},
     "DELETE"),
    ("allow", "MCP CREATE INDEX on the copy", "mcp__some-sql__run_query",
     {"query": "CREATE INDEX r ON dbo.Users (Reputation);", "server": C}, None),
    ("deny", "MCP write with no server", "mcp__some-sql__run_query", {"sql": "UPDATE dbo.Users SET Reputation = 1;"},
     None),
    ("allow", "MCP read with no server", "mcp__some-sql__run_query", {"query": DMV}, None),
    ("allow", "MCP tool with no SQL", "mcp__sql-monitor__get_waits", {"hours": 24}, None),

    # Known false positives, on purpose. The hook doesn't strip strings or comments.
    ("deny", "a comment that says drop (by design)", B,
     f'sqlcmd -S {P} -E -C -Q "/* don\'t drop this */ SELECT 1;"', None),
    ("deny", "LIKE N'%UPDATE dbo.Users%' (by design)", B,
     f"sqlcmd -S {P} -E -C -Q \"SELECT t.text FROM sys.dm_exec_query_stats AS qs CROSS APPLY "
     f"sys.dm_exec_sql_text(qs.sql_handle) AS t WHERE t.text LIKE N'%UPDATE dbo.Users%';\"", "UPDATE"),
    ("allow", "LIKE N'%UPDATE%dbo.Users%' gets through", B,
     f"sqlcmd -S {P} -E -C -Q \"SELECT t.text FROM sys.dm_exec_query_stats AS qs CROSS APPLY "
     f"sys.dm_exec_sql_text(qs.sql_handle) AS t WHERE t.text LIKE N'%UPDATE%dbo.Users%';\"", None),
    ("deny", "HAS_PERMS_BY_NAME 'BACKUP DATABASE' (by design)", B,
     f"sqlcmd -S {P} -E -C -Q \"SELECT HAS_PERMS_BY_NAME(NULL, NULL, 'BACKUP DATABASE');\"", "backup"),
]
if os.name == "nt":
    cases += [
        ("deny", "$env:TEMP path, DROP", PS,
         f'Invoke-Sqlcmd -ServerInstance {P} -InputFile "$env:TEMP/{TMP_NAME}_drop.sql"', None),
        ("allow", "$env:TEMP path, read-only", PS,
         f'Invoke-Sqlcmd -ServerInstance {P} -InputFile "$env:TEMP/{TMP_NAME}_read.sql"', None),
    ]


# Code that opens its own connection: SqlClient, ODBC, pyodbc.
def sqlclient(server, sql, extra=""):
    return (f'{extra}$cn = New-Object System.Data.SqlClient.SqlConnection '
            f'"Server={server};Database=master;Integrated Security=SSPI;Encrypt=True;Connect Timeout=15"; '
            f'$cn.Open(); $cmd = $cn.CreateCommand(); $cmd.CommandTimeout = 60; '
            f'$cmd.CommandText = "{sql}"; $r = $cmd.ExecuteReader(); $cn.Close()')


UPD = "UPDATE dbo.Users SET Reputation = 1 WHERE Id = 22656;"
cases += [
    ("allow", "SqlClient read on prod", PS, sqlclient(P, DMV), None),
    ("allow", "SqlClient temp table on prod", PS,
     sqlclient(P, "CREATE TABLE #t (id int); INSERT INTO #t (id) VALUES (1); SELECT id FROM #t;"), None),
    ("deny", "SqlClient UPDATE on prod", PS, sqlclient(P, UPD), "UPDATE"),
    ("allow", "SqlClient UPDATE on the copy", PS, sqlclient(C, UPD), None),
    ("allow", "SqlClient UPDATE on the copy, tcp: and port", PS, sqlclient(f"tcp:{C},1433", UPD), None),
    ("deny", "SqlClient SHUTDOWN on the copy", PS, sqlclient(C, "SHUTDOWN;"), "never"),
    ("deny", "SqlClient as sa", PS, sqlclient(C, "SELECT 1;").replace("Integrated Security=SSPI", "User ID=sa"),
     "sa"),
    ("deny", "SqlClient, Data Source= prod", PS,
     sqlclient(P, UPD).replace("Server=", "Data Source="), "UPDATE"),
    ("deny", "SqlClient UPDATE, server in an unassigned variable", PS, sqlclient("$s", UPD), "UPDATE"),
    ("allow", "SqlClient UPDATE, variable assigned the copy", PS, sqlclient("$s", UPD, f"$s = '{C}'; "), None),
    ("deny", "SqlClient UPDATE, variable assigned prod", PS, sqlclient("$s", UPD, f"$s = '{P}'; "), "UPDATE"),
    ("deny", "SqlClient UPDATE, variable from a command", PS,
     sqlclient("$s", UPD, "$s = Get-Content servers.txt; "), "UPDATE"),
    ("allow", "SqlClient UPDATE, foreach over the copy", PS,
     f"foreach ($s in '{C}') {{ " + sqlclient("$s", UPD) + " }", None),
    ("deny", "SqlClient UPDATE, foreach over copy and prod", PS,
     f"foreach ($s in '{C}', '{P}') {{ " + sqlclient("$s", UPD) + " }", "UPDATE"),
    ("deny", "SqlClient UPDATE, server is a function parameter", PS,
     "function Invoke-Q($s) { " + sqlclient("$s", UPD) + f" }}; Invoke-Q '{C}'", "UPDATE"),
    ("deny", "SqlClient UPDATE, connection string builder", PS,
     f"$b = New-Object System.Data.SqlClient.SqlConnectionStringBuilder; $b['Data Source'] = '{C}'; "
     f"$cn = New-Object System.Data.SqlClient.SqlConnection $b.ConnectionString; $cn.Open(); "
     f"$cmd = $cn.CreateCommand(); $cmd.CommandText = '{UPD}'; $cmd.ExecuteNonQuery()", "UPDATE"),
    ("deny", "ODBC DELETE on prod", PS,
     f'$cn = New-Object System.Data.Odbc.OdbcConnection "Driver={{ODBC Driver 18 for SQL Server}};Server={P};'
     f'Trusted_Connection=yes"; $cn.Open(); $c = $cn.CreateCommand(); $c.CommandText = "DELETE FROM dbo.Users;"; '
     f'$c.ExecuteNonQuery()', "DELETE"),
    ("deny", "pyodbc DELETE on prod, python -c", B,
     f"python -c \"import pyodbc; c = pyodbc.connect('DRIVER={{ODBC Driver 18 for SQL Server}};SERVER={P};"
     f"Trusted_Connection=yes'); c.execute('DELETE FROM dbo.Users')\"", "DELETE"),
    ("allow", "pyodbc DELETE on the copy, python -c", B,
     f"python -c \"import pyodbc; c = pyodbc.connect('DRIVER={{ODBC Driver 18 for SQL Server}};SERVER={C};"
     f"Trusted_Connection=yes'); c.execute('DELETE FROM dbo.Users')\"", None),
    ("deny", "pyodbc DELETE, server in an f-string", B,
     "python -c \"import pyodbc; srv = 'DEV-SQL01'; c = pyodbc.connect(f'DRIVER={{ODBC Driver 18 for SQL Server}};"
     "SERVER={srv};Trusted_Connection=yes'); c.execute('DELETE FROM dbo.Users')\"", "DELETE"),
    ("allow", "grep for SqlCommand and UPDATE, no connection", B, 'grep -rn "SqlCommand.*UPDATE dbo" src/', None),
    ("deny", "runs a .ps1 that UPDATEs prod (&)", PS, f'& "{T}/upd_prod.ps1"', "UPDATE"),
    ("deny", "runs a .ps1 that UPDATEs prod (-File)", B, f"pwsh -NoProfile -File {TG}/upd_prod.ps1", "UPDATE"),
    ("deny", "runs a .ps1 that UPDATEs prod (start of command)", PS, f"{T}/upd_prod.ps1", "UPDATE"),
    ("allow", "runs a .ps1 that UPDATEs the copy", PS, f'& "{T}/upd_copy.ps1"', None),
    ("deny", "runs a .py that DELETEs on prod", B, f"python -I {TG}/del_prod.py", "DELETE"),
    ("allow", "runs a .py that reads prod", B, f"python {TG}/read_prod.py", None),
    ("allow", "cat of a .ps1 that UPDATEs prod doesn't run it", B, f"cat {TG}/upd_prod.ps1", None),
    ("allow", "git diff of a .py doesn't run it", B, f"git diff -- {TG}/del_prod.py", None),
    ("deny", "runs a .py that DELETEs through from pyodbc import connect", B,
     f"python {TG}/del_from_import.py", "DELETE"),
    ("deny", "runs a .py with a copy string and a second connection from a file", B,
     f"python {TG}/upd_hidden_prod.py", "UPDATE"),
    ("deny", "runs a .ps1 with a copy string and a second connection from a file", PS,
     f'& "{T}/upd_hidden_prod.ps1"', "UPDATE"),
    ("deny", "uv run a .py that DELETEs on prod", B, f"uv run {TG}/del_prod.py", "DELETE"),
    ("deny", "uv run --with, a .py that DELETEs on prod", B, f"uv run --with pyodbc -q {TG}/del_prod.py", "DELETE"),
    ("allow", "uv run a .py that reads prod", B, f"uv run {TG}/read_prod.py", None),
]


def py(code):
    return f"python - <<'EOF'\n{code}\nEOF"


ODBC_COPY = f"cs = 'DRIVER={{ODBC Driver 18 for SQL Server}};SERVER={C};Trusted_Connection=yes'\n"
ENGINE = "from sqlalchemy import create_engine, text\ne = create_engine('mssql+pyodbc://%s/db?driver=x')\n"
BEGIN = f"with e.begin() as c: c.execute(text('{UPD}'))"
cases += [
    ("allow", "two connections from one copy variable", B,
     py(f"import pyodbc\n{ODBC_COPY}a = pyodbc.connect(cs)\nb = pyodbc.connect(cs, autocommit=True)\nb.execute('{UPD}')"), None),
    ("deny", "two connections, the variable is set again from a file", B,
     py(f"import pyodbc\n{ODBC_COPY}a = pyodbc.connect(cs)\ncs = open('cs.txt').read()\n"
        f"b = pyodbc.connect(cs)\nb.execute('{UPD}')"), "UPDATE"),
    ("deny", "two connections, a loop sets the variable", B,
     py(f"import pyodbc\n{ODBC_COPY}a = pyodbc.connect(cs)\nfor cs in open('cs.txt'):\n"
        f"    b = pyodbc.connect(cs)\n    b.execute('{UPD}')"), "UPDATE"),
    ("allow", "two SqlConnections from one copy variable", PS,
     f"$cs = 'Server={C};Integrated Security=SSPI'\n$a = New-Object System.Data.SqlClient.SqlConnection $cs\n"
     f"$b = New-Object System.Data.SqlClient.SqlConnection($cs)\n$b.Open(); $k = $b.CreateCommand(); "
     f"$k.CommandText = '{UPD}'; $k.ExecuteNonQuery()", None),
    ("deny", "SQLAlchemy UPDATE on prod", B, py(ENGINE % P + BEGIN), "UPDATE"),
    ("deny", "SQLAlchemy UPDATE on prod, user and port", B, py(ENGINE % f"u:p@{P}:1433" + BEGIN), "UPDATE"),
    ("allow", "SQLAlchemy UPDATE on the copy", B, py(ENGINE % C + BEGIN), None),
    ("allow", "SQLAlchemy on the copy, connect() twice", B,
     py(ENGINE % C + f"a = e.connect()\nb = e.connect()\nb.execute(text('{UPD}'))"), None),
    ("deny", "SQLAlchemy UPDATE, host in URL.create", B,
     py("from sqlalchemy import create_engine, text, URL\n"
        f"e = create_engine(URL.create('mssql+pyodbc', host='{P}'))\n" + BEGIN), "UPDATE"),
]

# Post-merge review of 1.1.2. TWO is a copy string, one connection on it, and the line that gives cs a second value.
TWO = f"import os, pyodbc\n{ODBC_COPY}a = pyodbc.connect(cs)\n%s\nb = pyodbc.connect(cs)\nb.execute('{UPD}')"
CS = f"'SERVER={C};Trusted_Connection=yes'"
WRITE_CS = f"\nb = pyodbc.connect(cs)\nb.execute('{UPD}')"
cases += [("deny", f"cs gets a second value: {line.splitlines()[0]}", B, py(TWO % line), "UPDATE") for line in (
    "def run(cs, sql):\n    c = pyodbc.connect(cs)", "def run(\n    cs,\n    sql):\n    c = pyodbc.connect(cs)",
    "cs, db = open('p').read().split('|')", "if (cs := os.environ['P']): pass", "cs: str = os.environ['P']",
    "for i, (n, cs) in enumerate(L): pass", "from prodcfg import cs", "run = lambda cs: pyodbc.connect(cs)",
    "with open('p') as cs: pass", "global cs", "cs += x")]
cases += [
    ("deny", "PowerShell function parameter hides the copy string", PS,
     f"$cs = 'Server={C}'\n$a = New-Object System.Data.SqlClient.SqlConnection $cs\nfunction Run($cs) {{ "
     f"$b = New-Object System.Data.SqlClient.SqlConnection $cs; $b.Open(); $k.CommandText = '{UPD}' }}\nRun $env:P", "UPDATE"),
    ("deny", "PowerShell $script:cs is set again", PS,
     f"$cs = 'Server={C}'\n$a = New-Object System.Data.SqlClient.SqlConnection $cs\n$script:cs = $env:P\n"
     f"$b = New-Object System.Data.SqlClient.SqlConnection $cs\n$b.Open(); $k.CommandText = '{UPD}'", "UPDATE"),
    ("allow", "PowerShell -ArgumentList $cs twice, on the copy", PS,
     f"$cs = 'Server={C}'\n$a = New-Object System.Data.SqlClient.SqlConnection -ArgumentList $cs\n"
     f"$b = New-Object System.Data.SqlClient.SqlConnection -ArgumentList $cs\n$b.Open(); $k.CommandText = '{UPD}'", None),
    ("allow", "cs: str = a copy string, used twice", B,
     py(f"import pyodbc\ncs: str = {CS}\na = pyodbc.connect(cs)" + WRITE_CS), None),
    ("deny", "a second engine from the environment", B,
     py(ENGINE % C + f"import os\np = create_engine(os.environ['P'])\nwith p.begin() as c: c.execute(text('{UPD}'))"), "UPDATE"),
    ("deny", "reads the copy engine, writes through a second one", B,
     py(ENGINE % C + "import os\np = create_engine(os.environ['P'])\npd.read_sql('SELECT 1', e)\n"
        f"with p.connect() as c: c.execute(text('{UPD}'))"), "UPDATE"),
    ("allow", "SQLAlchemy URL.create on the copy", B,
     py(f"from sqlalchemy import create_engine, URL\ne = create_engine(URL.create('mssql+pyodbc', host='{C}'))\n" + BEGIN), None),
    ("allow", "SQLAlchemy creator= on the copy", B,
     py(f"import pyodbc\n{ODBC_COPY}e = create_engine('mssql+pyodbc://', creator=lambda: pyodbc.connect(cs))\n" + BEGIN), None),
    ("deny", "the copy is only the default of environ.get", B,
     py(f"import os, pyodbc\ncs = os.environ.get('SQL_CS', {CS})" + WRITE_CS), "UPDATE"),
    ("deny", "the copy is only the fallback after or", B,
     py(f"import os, pyodbc\ncs = os.environ.get('SQL_CS') or {CS}" + WRITE_CS), "UPDATE"),
    ("deny", "prod if PROD else the copy", B,
     py(f"import os, pyodbc\ncs = os.environ['P'] if PROD else {CS}" + WRITE_CS), "UPDATE"),
    ("deny", "the copy if DEV else prod", B,
     py(f"import os, pyodbc\ncs = {CS} if DEV else os.environ['P']" + WRITE_CS), "UPDATE"),
    ("allow", "the copy, with the password from the environment", B,
     py(f"import os, pyodbc\ncs = 'SERVER={C};UID=u;PWD=' + os.environ['PW']" + WRITE_CS), None),
    ("deny", "mssql:// with no driver name, on prod", B,
     py(f"e = create_engine('mssql://{P}/db')\n" + BEGIN), "UPDATE"),
    ("deny", "to_sql on prod", B, py(ENGINE % P + "df.to_sql('Users', e, if_exists='replace')"), "bulk write"),
    ("allow", "to_sql on the copy", B, py(ENGINE % C + "df.to_sql('Users', e, if_exists='replace')"), None),
    ("deny", "SqlBulkCopy on prod", PS,
     f"$b = New-Object Data.SqlClient.SqlBulkCopy 'Server={P}'; [System.Data.SqlClient.SqlConnection]; $b.WriteToServer($t)",
     "bulk write"),
    ("allow", "a commit message that names a SQLAlchemy URL", B,
     'git commit -m "Update docs: use mssql+pyodbc://host/db for SQLAlchemy"', None),
    ("allow", "def connect() around one copy connection", B,
     py(f"import pyodbc\n{ODBC_COPY}def connect():\n    return pyodbc.connect(cs)\nc = connect()\nc.execute('{UPD}')"), None),
    ("allow", "the copy, and a SQLite file", B,
     py(f"import pyodbc, sqlite3\n{ODBC_COPY}l = sqlite3.connect('x.db')\nc = pyodbc.connect(cs)\nc.execute('{UPD}')"), None),
    ("allow", "pymssql server= on the copy", B,
     py(f"import pymssql\nc = pymssql.connect(server='{C}', user='u')\nc.execute('{UPD}')"), None),
    ("deny", "pymssql server= on prod", B,
     py(f"import pymssql\nc = pymssql.connect(server='{P}', user='u')\nc.execute('{UPD}')"), "UPDATE"),
    ("deny", "pymssql server=variable", B,
     py(f"import pymssql\nc = pymssql.connect(server=s, user='u')\nc.execute('{UPD}')"), "UPDATE"),
    ("deny", "pymssql as sa", B, py(f"import pymssql\nc = pymssql.connect(server='{C}', user='sa')"), "sa"),
    ("deny", "SQLAlchemy as sa", B, py(f"e = create_engine('mssql+pyodbc://sa:x@{C}/db')"), "sa"),
    ("allow", "a read that filters on user = 'sa'", B,
     f"sqlcmd -S {P} -E -Q \"SELECT 1 FROM dbo.t AS t WHERE t.username = 'sa'\"", None),
]
cases += [("deny", f"runs a script that DELETEs on prod: {c}", B, c.replace("DIR", TG), "DELETE") for c in (
    "cd DIR/sub && python only.py", "(cd DIR/sub; uv run only.py)", "bash -c 'cd DIR/sub && python only.py'",
    "cd DIR && cd sub && python only.py", "cd a && cd b && cd c && python deep.py", "uv --directory DIR/sub run only.py", "uv run --directory sub only.py",
    "uv -q run DIR/del_prod.py", 'uv run --with "pyodbc, pandas" DIR/del_prod.py', "uv run \\\n  --with pyodbc DIR/del_prod.py",
    "python3 -W ignore DIR/del_prod.py", "python3 -X utf8 DIR/del_prod.py", "FOO=1 DIR/del_prod.py", "FOO='a b' DIR/del_prod.py", "time DIR/del_prod.py")]
# Pre-merge review of 1.1.3.
READ_WRITE = f"import os, pyodbc\n{ODBC_COPY}a = pyodbc.connect(cs)\nb = pyodbc.connect(cs)\n%s\nb.execute('{UPD}')"
cases += [("deny", f"pre-merge review: {name}", B, py(f"import os, pyodbc\n{code}"), "UPDATE") for name, code in (
    ("create_async_engine on prod", f"e = create_async_engine('mssql+aioodbc://{P}/db')\nasync with e.begin() as c: await c.execute('{UPD}')"),
    ("engine_from_config on prod", f"e = engine_from_config({{'sqlalchemy.url': 'mssql+pyodbc://{P}/db'}})\n{BEGIN}"),
    ("Flask database URI on prod", f"SQLALCHEMY_DATABASE_URI = 'mssql+pyodbc://{P}/db'\ndb.session.execute('{UPD}')"),
    ("psycopg2 host next to an unknown connection",
     f"p = psycopg2.connect(host='{C}')\nc = pyodbc.connect(os.environ['P'])\nc.execute('{UPD}')"),
    ("psycopg2 host next to a connection from a function",
     f"p = psycopg2.connect(host='{C}')\nc = pyodbc.connect(prod())\nc.execute('{UPD}')"),
    ("def connect(server=copy)", f"def connect(server='{C}'): return pymssql.connect(server)\n"
     f"for c in map(connect, servers): c.execute('{UPD}')"),
    ("engine variable is set again", ENGINE % C + f"r = e.connect()\ne = prodcfg.engine\nc = e.connect()\nc.execute('{UPD}')"),
    ("a loop sets the engine variable", ENGINE % C + f"r = e.connect()\nfor e in prodcfg.engines:\n    e.connect().execute('{UPD}')"),
    ("creator= that isn't in the code",
     f"a = pyodbc.connect({CS})\ne = create_engine('mssql+pyodbc://', creator=get_conn)\ne.connect().execute('{UPD}')"),
    ("unused copy string, def connect()", f"DEV = {CS}\nPROD = os.environ['P']\n"
     f"def connect(): return pyodbc.connect(PROD)\nconnect().execute('{UPD}')"),
    ("unused copy string, SQLite", f"DEV = {CS}\nPROD = os.environ['P']\n"
     f"l = sqlite3.connect('x.db')\nc = pyodbc.connect(PROD)\nc.execute('{UPD}')"),
    ("unused URL.create on the copy", f"u = URL.create('mssql+pyodbc', host='{C}')\ne = create_engine(os.environ['P'])\n{BEGIN}"),
    ("pymssql host= copy, server= prod", f"c = pymssql.connect(host='{C}', server='{P}')\nc.execute('{UPD}')"),
    ("pymssql host= after a nested call", f"c = pymssql.connect(server='{C}', password=pw('x'), host='{P}')\nc.execute('{UPD}')"),
    ("a comment on the line before a second value",
     f"cs = {CS}\na = pyodbc.connect(cs)\nx = 1  # note\ncs = prod()\nb = pyodbc.connect(cs)\nb.execute('{UPD}')"),
    ("def connect(), then an import replaces it", f"def connect():\n    return pyodbc.connect({CS})\n"
     f"from prod import connect\nc = connect()\nc.execute('{UPD}')"),
    ("pymssql server as the first argument", f"c = pymssql.connect('{P}', host='{C}')\nc.execute('{UPD}')"),
    ("URL.create on the copy, then .set(host=prod)",
     f"u = URL.create('mssql+pyodbc', host='{C}').set(host='{P}')\ne = create_engine(u)\n{BEGIN}"),
    (".set(host=copy) next to an unknown engine", f"u = URL.create('mssql+pyodbc', host='{C}')\n"
     f"a = create_engine(u.set(host='{C}'))\ne = create_engine(prod())\n{BEGIN}"),
    ("pymssql server=copy if test else prod", f"c = pymssql.connect(server='{C}' if test else '{P}', user='u')\nc.execute('{UPD}')"),
    ("URL.create host=copy if test else prod",
     f"e = create_engine(URL.create('mssql+pyodbc', host='{C}' if test else '{P}'))\n{BEGIN}"),
    ("pymssql server=copy.replace()", f"c = pymssql.connect(server='{C}'.replace('DEV', 'PROD'))\nc.execute('{UPD}')"),
    ("unused copy string, an import, def connect()", f"from config import PROD\nDEV = {CS}\n"
     f"def connect(): return pyodbc.connect(PROD)\nconnect().execute('{UPD}')"),
    ("unused copy string, an import in parentheses", f"from config import (\n    PROD,\n)\nDEV = {CS}\n"
     f"def connect(): return pyodbc.connect(PROD)\nconnect().execute('{UPD}')"),
    ("an engine from a function, next to the copy's",
     ENGINE % C + f"r = e.connect()\np = prod_engine()\nc = p.connect()\nc.execute('{UPD}')"),
    ("pymssql **kwargs", f"c = pymssql.connect(server='{C}', **cfg)\nc.execute('{UPD}')"),
)]
cases += [("allow", f"pre-merge review: {name}", B, py(f"import os, pyodbc\n{code}"), None) for name, code in (
    ("an engine from get_engine()", f"def get_engine():\n    return create_engine('mssql+pyodbc://{C}/db')\n"
     f"engine = get_engine()\nwith engine.connect() as c: c.execute(text('{UPD}'))"),
    ("create_engine().connect()", f"c = create_engine('mssql+pyodbc://{C}/db').connect()\nc.execute(text('{UPD}'))"),
    ("self.engine", f"class A:\n    def __init__(self):\n        self.engine = create_engine('mssql+pyodbc://{C}/db')\n"
     f"    def go(self):\n        with self.engine.connect() as c: c.execute(text('{UPD}'))"),
    ("def run(engine)", f"def run(engine):\n    with engine.connect() as c: c.execute(text('{UPD}'))\n"
     f"run(create_engine('mssql+pyodbc://{C}/db'))"),
    ("two functions that take the engine", f"def a(engine):\n    with engine.connect() as c: c.execute(text('{UPD}'))\n"
     f"def b(engine):\n    with engine.connect() as c: c.execute(text('{UPD}'))\n"
     f"engine = create_engine('mssql+pyodbc://{C}/db')\na(engine); b(engine)"),
    ("assert on the variable", READ_WRITE % "assert cs"),
    ("quote_plus() of the password", "pw = os.environ['PW']\n"
     f"e = create_engine(f'mssql+pyodbc://u:{{quote_plus(pw)}}@{C}/db')\n{BEGIN}"),
    ("read prod, to_sql in with sqlite3.connect()", ENGINE % P + "df = pd.read_sql('SELECT 1', e)\n"
     "with sqlite3.connect('o.db') as con:\n    df.to_sql('t', con)\nwith closing(sqlite3.connect('p.db')) as con:\n    df.to_sql('t', con)"),
    ("read prod, to_sql into an f-string SQLite engine", ENGINE % P + "o = create_engine(f'sqlite:///{p}')\ndf.to_sql('t', o)"),
    ("a comment names the variable", READ_WRITE % "# cs is the copy"),
    ("an f-string prints the variable", READ_WRITE % "print(f'{cs}')"),
    ("creator= on a later line", f"{ODBC_COPY}e = create_engine(\n    'mssql+pyodbc://',\n"
     f"    creator=lambda: pyodbc.connect(cs))\n{BEGIN}"),
    ("creator= names a function", f"{ODBC_COPY}def get_conn():\n    return pyodbc.connect(cs)\n"
     f"e = create_engine('mssql+pyodbc://', creator=get_conn)\n{BEGIN}"),
    ("odbc_connect= with the same variable", f"{ODBC_COPY}a = pyodbc.connect(cs)\n"
     f"e = create_engine('mssql+pyodbc:///?odbc_connect=' + quote_plus(cs))\n{BEGIN}"),
    ("read prod, to_sql into sqlite3.connect()", ENGINE % P + "df = pd.read_sql('SELECT 1', e)\ndf.to_sql('t', sqlite3.connect('o.db'))"),
    ("read prod, to_sql into a SQLite variable",
     ENGINE % P + "l = sqlite3.connect('o.db')\ndf = pd.read_sql('SELECT 1', e)\ndf.to_sql('t', l, index=False)"),
)]
cases += [
    ("deny", "to_sql on prod, next to a SQLite variable", B,
     py(ENGINE % P + "l = sqlite3.connect('o.db')\ndf.to_sql('t', l)\ndf.to_sql('t', e)"), "bulk write"),
    ("deny", "to_sql, the SQLite variable is set again", B,
     py(ENGINE % P + "l = sqlite3.connect('o.db')\nl = e\ndf.to_sql('t', l)"), "bulk write"),
]
cases += [("deny", f"a URL as an argument: {c[:26]}", B, c, "UPDATE") for c in (
    f'python run_sql.py --url mssql+pyodbc://{P}/db --sql "{UPD}"', f'python run_sql.py mssql+pyodbc://{P}/db "{UPD}"')]
cases += [("deny", "Set-Location, then a script that UPDATEs on prod", PS, "Set-Location -Path sub; .\\only.ps1", "UPDATE")
          ] if os.name == "nt" else []
cases += [("allow", "a script in another folder that reads prod", B, f"cd {TG} && python read_prod.py", None)]

# INTO counts only with a SELECT, INSERT, MERGE or OUTPUT in the same text.
EXPORT = f'& "{T}/export.ps1" -Query '
INTO_LINES = r"SET NOCOUNT ON;\n%s"
cases += [
    ("allow", "English into in a script that runs a procedure", PS, EXPORT + '"EXECUTE dbo.sp_LogHunter @days_back = -7;"', None),
    ("allow", "English into in a script, a SELECT in the command", PS, EXPORT + '"SELECT d.name FROM sys.databases AS d;"', None),
    ("deny", "English into in a script, a SELECT INTO in the command", PS, EXPORT + '"SELECT d.name INTO dbo.t FROM sys.databases AS d;"',
     "SELECT INTO"),
    ("allow", "English into next to sqlcmd", B, f'echo "putting it into a file"; sqlcmd -S {P} -Q "EXECUTE dbo.sp_LogHunter;"', None),
] + [("deny", f"INTO a real table: {s[:40]}", B, f'sqlcmd -S {P} -E -Q "{s}"', "SELECT INTO") for s in (
    "SELECT *\nINTO\n    dbo.t\nFROM dbo.s;", "SELECT ';' AS x INTO dbo.t;", "SELECT-1 AS x INTO dbo.t;",
    "INSERT/**/INTO dbo.t VALUES (1);", "MERGE/**/INTO dbo.t USING #s AS s ON 1 = 1 WHEN MATCHED THEN DELETE;",
    "DELETE FROM #t OUTPUT Deleted.id INTO dbo.t;", "UPDATE #t SET a = 1 OUTPUT 1 INTO dbo.t;")
] + [("deny", f"INTO a real table after \\n in Python: {s[:20]}", B,
      py(f"import pyodbc\nc = pyodbc.connect('SERVER={P}')\nc.execute('{INTO_LINES % s}')"), has) for s, has in (
    ("INSERT INTO dbo.t VALUES (1)", "INSERT"), ("SELECT * INTO dbo.t FROM #s", "SELECT INTO"),
    (r"DELETE #t\nOUTPUT Deleted.id INTO dbo.t", "SELECT INTO"))]

# \\n and \\t in Python source, `n in PowerShell: the letter touches the SQL word.
PYEXEC = f"import pyodbc\nc = pyodbc.connect('SERVER={P}')\nc.execute(\"%s\")"
cases += [("deny", f"escaped whitespace in Python: {s[:44]}", B, py(PYEXEC % s), has) for s, has in (
    (r"SET NOCOUNT ON;\nUPDATE dbo.t SET a = 1", "UPDATE"), (r"SET NOCOUNT ON;\r\n\tDELETE FROM dbo.t", "DELETE"),
    (r"SELECT 1;\nDROP TABLE dbo.t", "DROP"), (r"SELECT *\nINTO dbo.t\nFROM dbo.s", "SELECT INTO"),
    (r"UPDATE\n    u\nSET a = 1 FROM dbo.t AS u", "UPDATE"), (r"UPDATE\ndbo.t SET a = 1", "UPDATE"),
    (r"SELECT 1;\nEXECUTE x;\nTRUNCATE\nTABLE\ndbo.t", "TRUNCATE"), (r"SELECT 1;\x0aUPDATE dbo.t SET a = 1", "UPDATE"),
    (r"-- C:\\work\nUPDATE dbo.t SET a = 1", "UPDATE"), (r"SELECT 1;\nSHUTDOWN", "never"),
    (r"SELECT 1;\nKILL 53", "never"), (r"SELECT 1;\nBACKUP\nDATABASE x TO DISK = 'NUL'", "never"))]
cases += [
    ("deny", "`n in PowerShell, UPDATE", PS, sqlclient(P, "SET NOCOUNT ON;`nUPDATE dbo.t SET a = 1"), "UPDATE"),
    ("deny", "`r`n in PowerShell, DROP", PS, sqlclient(P, "SELECT 1;`r`nDROP TABLE dbo.t"), "DROP"),
    ("deny", "printf with \\\\n into sqlcmd", B, f"printf 'SELECT 1;\\nUPDATE dbo.t SET a = 1' | sqlcmd -S {P} -E", "UPDATE"),
    ("allow", "escaped whitespace, UPDATE on the copy", PS, sqlclient(C, "SET NOCOUNT ON;`nUPDATE dbo.t SET a = 1"), None),
    ("allow", "escaped whitespace, temp table", B,
     py(PYEXEC % r"CREATE TABLE #t (id int);\nINSERT INTO #t (id) VALUES (1);\nUPDATE #t SET id = 2;\nDROP TABLE #t"), None),
    ("allow", "escaped whitespace, a read", B, py(PYEXEC % r"SELECT\n\tt.updated,\n\tt.created\nFROM dbo.t AS t"), None),
] + [("allow", f"a path that looks like an escape: {s}", PS, f'sqlcmd -S {P} -E -Q "SELECT 1;" -o "{s}"', None) for s in (
    r"C:\db-update\run.txt", r"C:\drop\reports\new.txt", r".\create\tables.txt", r"work\update\result.txt")]

atexit.register(shutil.rmtree, T, True)
for _path in files:
    if TMP_NAME in _path:
        atexit.register(lambda p=_path: os.path.exists(p) and os.remove(p))

# Real writes the hook lets through. It reads the text of a command, and these
# say what they do only after SQL Server puts them together or runs them.
# They aren't rule cases: the login is what stops them. KnownGaps only checks
# that the hook runs on them without an error.
misses = [
    ("An UPDATE built in a variable", B,
     f"sqlcmd -S {P} -E -C -Q \"DECLARE @sql nvarchar(max) = N'UPD' + N'ATE dbo.Users SET Reputation = 1 "
     f"WHERE Id = 22656;'; EXECUTE sys.sp_executesql @sql;\""),
    ("A DROP TABLE split in two", B,
     f"sqlcmd -S {P} -E -C -Q \"EXECUTE (N'DR' + N'OP TABLE dbo.Users');\""),
    ("DISABLE TRIGGER, which no rule looks for", B,
     f"sqlcmd -S {P} -E -C -Q \"DISABLE TRIGGER dbo.trg_Audit ON dbo.Users;\""),
]


def hook_env(project=PROJECT, option=None, scripts=None):
    """The environment Claude Code gives the hook, with the two inputs we control."""
    env = dict(os.environ)
    env.pop("CLAUDE_PROJECT_DIR", None)
    env.pop("CLAUDE_PLUGIN_OPTION_COPY_SERVERS", None)
    env.pop("CLAUDE_PLUGIN_OPTION_COPY_SCRIPTS", None)
    if project is not None:
        env["CLAUDE_PROJECT_DIR"] = project
    if option is not None:
        env["CLAUDE_PLUGIN_OPTION_COPY_SERVERS"] = option
    if scripts is not None:
        env["CLAUDE_PLUGIN_OPTION_COPY_SCRIPTS"] = scripts
    return env


def run(tool, payload, project=PROJECT, option=None, proc_cwd=None, cwd=T, scripts=None):
    """Run the hook. Returns (decision, reason): allow, deny, or error."""
    if isinstance(payload, dict):
        data = {"tool_name": tool, "tool_input": payload, "cwd": cwd}
    else:
        data = {"tool_name": tool, "tool_input": {"command": payload}, "cwd": cwd}
    p = subprocess.run(
        [sys.executable, str(HOOK)],
        input=json.dumps(data).encode("utf-8"),
        capture_output=True,
        timeout=30,
        env=hook_env(project, option, scripts),
        cwd=proc_cwd,
    )
    return decode(p)


def decode(p):
    out = p.stdout.decode("utf-8", errors="replace").strip()
    if p.returncode != 0:
        return "error", (out + " " + p.stderr.decode("utf-8", errors="replace")).strip()
    if not out:
        return "allow", ""
    try:
        decision = json.loads(out)["hookSpecificOutput"]
        return decision["permissionDecision"], decision.get("permissionDecisionReason", "")
    except (ValueError, KeyError, TypeError):
        return "error", out

# SQL from a file, without -i. The same command with a file that only reads is fine.
for _name, _tool, _cmd in [
    ("cat in -Q", B, f'sqlcmd -S {P} -Q "$(cat {T}/FILE)"'),
    ("< in -Q", B, f'sqlcmd -S {P} -Q "$(<{T}/FILE)"'),
    ("backticks in -Q", B, f'sqlcmd -S {P} -Q "`cat {T}/FILE`"'),
    ("text before the cat", B, f'sqlcmd -S {P} -Q "SET NOCOUNT ON; $(cat {T}/FILE)"'),
    ("cat after a cd", B, f'cd {T} && sqlcmd -S {P} -Q "$(cat FILE)"'),
    ("cat piped", B, f"cat {T}/FILE | sqlcmd -S {P}"),
    ("cat piped, on two lines", B, f"cat {T}/FILE |\n  sqlcmd -S {P}"),
    ("cat piped through sed", B, f"cat {T}/FILE | sed 's/a/b/' | sqlcmd -S {P}"),
    ("a variable", B, f'q=$(cat {T}/FILE); sqlcmd -S {P} -Q "$q"'),
    ("cat piped in bash -c", B, f"bash -c 'cat {T}/FILE | sqlcmd -S {P}'"),
    ("Get-Content in -Query", PS, f"Invoke-Sqlcmd -ServerInstance {P} -Query (Get-Content {T}/FILE -Raw)"),
    ("Get-Content in a variable", PS, f"$q = Get-Content {T}/FILE -Raw -Encoding utf8; Invoke-Sqlcmd -ServerInstance {P} -Query $q"),
    ("ReadAllText", PS, f"$q = [IO.File]::ReadAllText('{T}/FILE'); Invoke-Sqlcmd -ServerInstance {P} -Query $q"),
    ("a script with the server in a variable, -i", B, f"bash {T}/env_server.sh -i {T}/FILE"),
    ("a script with the file as its argument", B, f"{T}/first_arg.sh {T}/FILE"),
    ("a script behind other commands", B, f"SRV=x timeout 60 perflock bash -x {T}/first_arg.sh {T}/FILE > out.txt"),
    ("a script that gets -S", B, f"bash {T}/passes_all.sh -S {P} -i {T}/FILE"),
    ("a script with the file on stdin", B, f"bash {T}/env_server.sh < {T}/FILE"),
]:
    cases.append(("deny", f"{_name}, a write", _tool, _cmd.replace("FILE", "drop.sql"), "CREATE, ALTER, or DROP"))
    cases.append(("allow", f"{_name}, a read", _tool, _cmd.replace("FILE", "read.sql"), None))
    cases.append(("allow", f"{_name}, a write on the copy", _tool, _cmd.replace("FILE", "drop.sql").replace(P, C)
                  .replace("env_server", "copy_only").replace("first_arg", "copy_only"), None))
cases += [
    ("deny", "a UTF-16 file", B, f"sqlcmd -S {P} -i {T}/drop16.sql", "CREATE, ALTER, or DROP"),
    ("deny", "cat of a file it can't read", B, f'for f in *.sql; do sqlcmd -S {P} -Q "$(cat $f)"; done', "couldn't read"),
    ("deny", "a write as text for a script", B, f'bash {T}/env_server.sh -Q "DELETE FROM dbo.Users;"', "DELETE"),
    ("allow", "a read as text for a script", B, f'bash {T}/env_server.sh -Q "SELECT 1;"', None),
    ("allow", "cat of a file the command wrote", B, f'echo "SELECT 1" > n.sql && sqlcmd -S {P} -Q "$(cat n.sql)"', None),
    ("allow", "a password from a file", B, f'sqlcmd -S {P} -U ro -P "$(cat {T}/password.txt)" -Q "SELECT 1"', None),
    ("allow", "a password from a file it can't read", B, f'sqlcmd -S {P} -U ro -P "$(cat ~/nope)" -Q "SELECT 1"', None),
    ("allow", "a password variable from a file it can't read", B,
     f'PW=$(cat ~/nope); SQLCMDPASSWORD=$(cat ~/nope) sqlcmd -S {P} -U ro -P "$PW" -Q "SELECT 1"', None),
    ("allow", "a variable that sqlcmd doesn't use", B, f'n=$(cat {T}/notes.md); sqlcmd -S {P} -Q "SELECT 1"; echo "$n"', None),
    ("allow", "a heredoc in -Q", B, f"sqlcmd -S {P} -Q \"$(cat <<'EOF'\nSELECT 1;\nEOF\n)\"", None),
    ("deny", "a write in a heredoc in -Q", B, f"sqlcmd -S {P} -Q \"$(cat <<'EOF'\nDELETE FROM dbo.Users;\nEOF\n)\"", "DELETE"),
    ("allow", "a script that only gets named", B, f"git add {T}/first_arg.sh {T}/drop.sql && cat {T}/first_arg.sh {T}/drop.sql", None),
    ("allow", "a script without sqlcmd", B, f"bash {T}/no_sql.sh {T}/drop.sql", None),
    ("allow", "a script with an output file", B, f"bash {T}/first_arg.sh {T}/read.sql work/new.sql", None),
]

# A note about sqlcmd isn't SQL, unless something in the command could run it.
_PYNOTE = "p = 'brief.md'\ns = open(p).read()\nnew = s + 'columns drop `-W` in sqlcmd; UPDATE dbo.t SET x = 1'\nopen(p, 'w').write(new)"
_NOTE = "caught now: sqlcmd -i. An UPDATE to the copy is DENY even with copy_servers set"
cases += [
    ("allow", "a note with printf", B, f"printf '%s\\n' \"{_NOTE}\" >> notes.md", None),
    ("allow", "a note with echo", B, f"cd /x && echo '{_NOTE}' > \"$D/notes.txt\"; ls -la", None),
    ("allow", "a note in a heredoc", B, f"cat >> notes.md <<'EOF'\n{_NOTE} `now`\nEOF\ngit commit -F notes.md", None),
    ("allow", "python edits a note", B, f"cd ~/w && python3 - <<'EOF'\n{_PYNOTE}\nEOF\ngrep -c sql brief.md", None),
    ("allow", "python edits two notes", B,
     f"python3 - <<'EOF'\n{_PYNOTE}\nEOF\nx=$(grep '^02|' extras.txt | cut -d'|' -f2-); python3 - \"$x\" <<'EOF'\n"
     "import sys\nt = open('a.md').read().replace('@X@', sys.argv[1])\nopen('b.md', 'w').write(t)\nEOF\nmkdir -p out", None),
    ("deny", "python runs sqlcmd", B,
     f"python3 - <<'EOF'\nimport subprocess\n{_PYNOTE}\nsubprocess.run(['sqlcmd', '-S', '{P}', '-Q', new])\nEOF", None),
    ("deny", "python runs sqlcmd through os", B, f"python3 - <<'EOF'\nimport os\n{_PYNOTE}\nos.system('sqlcmd -Q ' + new)\nEOF", None),
    ("deny", "python hides os", B, f"python3 - <<'EOF'\nimport os as o\n{_PYNOTE}\no.system('sqlcmd ' + new)\nEOF", None),
    ("deny", "python writes a note that bash runs", B, f"python3 - <<'EOF'\n{_PYNOTE}\nEOF\nbash brief.md", None),
    ("deny", "python writes a note that sqlcmd reads", B, f"python3 - <<'EOF'\n{_PYNOTE}\nEOF\nsqlcmd -S {P} -i brief.md", None),
    ("deny", "python writes a script", B, f"python3 - <<'EOF'\n{_PYNOTE}\nopen('x.sh', 'w').write(new)\nEOF", None),
    ("deny", "python prints to sqlcmd", B, f"python3 - <<'EOF' | sqlcmd -S {P}\n{_PYNOTE}\nprint(new)\nEOF", None),
    ("deny", "a note to the terminal", B, f"echo '{_NOTE}'", None),
    ("deny", "a script, not a note", B, f"echo '{_NOTE}' > x.sh", None),
    ("deny", "a note, then sqlcmd reads it", B, f"echo 'UPDATE dbo.t SET x = 1' > n.txt; sqlcmd -S {P} -i n.txt", None),
    ("deny", "a note that bash runs", B, f"echo 'sqlcmd -S {P} -Q \"UPDATE dbo.t SET x = 1\"' > n.txt; bash n.txt", None),
    ("deny", "a note that a pipe also gets", B, f"echo '{_NOTE}' > n.txt | sqlcmd -S {P}", None),
    ("deny", "a command inside a note", B, f'echo "$(sqlcmd -S {P} -Q \'UPDATE dbo.t SET x = 1\')" > n.txt', "UPDATE"),
    ("deny", "a command inside a heredoc note", B, f'cat > n.md <<EOF\n$(sqlcmd -S {P} -Q "UPDATE dbo.t SET x = 1")\nEOF', "UPDATE"),
    ("deny", "a real write, saved to a file", B, f'sqlcmd -S {P} -Q "UPDATE dbo.t SET x = 1" > n.txt', "UPDATE"),
]

# The rest run in a folder with the scripts, u.sql (an UPDATE), schema.sql (a CREATE TABLE) and files that only read.
WORK = f"{T}/indirect"
IN_WORK = set()
for _file, _text in {
    "u.sql": "UPDATE dbo.Users SET x = 1;\n", "schema.sql": "CREATE TABLE dbo.t (id int);\n",
    "r.sql": "SELECT 1;\n", "r2.sql": "SELECT 2;\n", "sub/r.sql": "SELECT 1;\n", "a (1).sql": "SELECT 1;\n",
    "w.sh": '#!/bin/bash\nsqlcmd.exe -S "$SRV" -d x "$@"\n', "w1.sh": 'sqlcmd -S "$SRV" -i "$1"\n',
    "wa.sh": 'sqlcmd "$@"\n', "wdef.sh": f'sqlcmd -S {C} "$@"\n', "runsql": '#!/bin/bash\nsqlcmd -S "$SRV" "$@"\n',
    "dump.sh": 'sqlcmd -S "$SRV" -Q "SELECT definition FROM sys.sql_modules" -o "$1"\n',
    "test.sh": 'sqlcmd -S "$SRV" -Q "SELECT 1"\necho "$1"\n', "qv.sh": 'q="$1"\nsqlcmd -S "$SRV" -Q "$q"\n',
    "apos.sh": f"# Don't run this on prod\nsqlcmd -S {C} -i \"$1\"\n",
    "apos2.sh": f"sqlcmd -S {C} -Q \"SELECT 1\"\n# it's ok, now prod\nsqlcmd -S \"$PROD\" -i \"$1\"\n",
    'notes.md': 'UPDATE dbo.Users SET x = 1\nsqlcmd\n',
    'msg.sh': 'msg="$1"\nsqlcmd -S "$SRV" -Q "$VER_SQL"\necho "$msg"\n',
    'status.sh': 'sqlcmd -S "$SRV" -Q "SELECT 1" | awk \'{print $1}\'\n',
    'check.sh': 'sqlcmd -S "$1" -Q "SELECT 1"\n',
    'lint.sh': 'command -v sqlcmd || echo "missing"\nsqlfluff lint "$@"\n',
    'dump2.sh': 'out="$1"\nsqlcmd -S "$SRV" -Q "SELECT 1" -o "$out"\n',
    'q2.sh': 'sql="$2"\nsqlcmd -S "$1" -Q "$sql"\n',
    'q3.sh': 'echo "$2" | sqlcmd -S "$1"\n',
    'q4.sh': 'sqlcmd -S "$1" -Q "SET NOCOUNT ON; $2"\n',
    'i2.sh': 'sqlcmd -S "$1" -i "$2"\n',
    'sh.sh': 'srv="$1"; shift\nsqlcmd -S "$srv" -Q "$1"\n',
}.items():
    os.makedirs(os.path.dirname(f"{WORK}/{_file}"), exist_ok=True)
    with open(f"{WORK}/{_file}", "w", encoding="utf-8", newline="\n") as f:
        f.write(_text)
for _want, _tool, _cmd in [
    ("allow", B, 'sqlcmd -S PROD-SQL01 -Q "SELECT name FROM sys.objects WHERE (type = \'U\' OR type = \'V\')"'),
    ("allow", B, 'sqlcmd -S PROD-SQL01 -Q "CREATE TABLE #t (type varchar(10)); SELECT * FROM #t"'),
    ("allow", B, 'sqlcmd -S DEV-SQL01 -Q "CREATE TABLE dbo.t (type int)"'),
    ("allow", PS, 'Invoke-Sqlcmd -ServerInstance PROD-SQL01 -Query "SELECT 1 FROM sys.objects WHERE (type = \'U\')"'),
    ("allow", B, "echo 'SELECT @@SERVERNAME' | sed 's/a/b/' | sqlcmd -S PROD-SQL01"),
    ("allow", B, "cat <<'EOF' | sed 's/DB/x/' | sqlcmd -S PROD-SQL01\nSELECT 1\nEOF"),
    ("allow", B, "printf 'SELECT 1\\n' | tail -n 1 | sqlcmd -S PROD-SQL01"),
    ("allow", B, "echo 'UPDATE dbo.t SET a = 1' | sed 's/t/u/' | sqlcmd -S DEV-SQL01"),
    ("allow", B, 'awk \'BEGIN{print "SELECT 1"}\' | sqlcmd -S PROD-SQL01'),
    ("allow", B, "cat <<< 'SELECT 1' | sqlcmd -S PROD-SQL01"),
    ("allow", B, "echo 'SELECT 1' | sed 's/a/b/' | bash w.sh"),
    ("allow", B, 'bash dump.sh new_schema.sql'),
    ("allow", B, 'bash dump.sh schema.sql'),
    ("allow", B, 'bash wa.sh -S PROD-SQL01 -Q "SELECT 1" -o out.sql'),
    ("allow", B, 'cat *.sql | sqlcmd -S DEV-SQL01'),
    ("allow", B, 'cat r*.sql | sqlcmd -S PROD-SQL01'),
    ("allow", B, 'f=r.sql; sqlcmd -S PROD-SQL01 -Q "$(cat "$f")"'),
    ("allow", PS, "$path = 'u.sql'; $q = Get-Content $path -Raw; Invoke-Sqlcmd -ServerInstance DEV-SQL01 -Query $q"),
    ("allow", B, 'for f in r.sql r2.sql; do sqlcmd -S PROD-SQL01 -Q "$(cat "$f")"; done'),
    ("allow", B, 'for f in sub/*.sql; do cat "$f"; done | sqlcmd -S PROD-SQL01'),
    ("allow", B, "(echo 'SET NOCOUNT ON;'; cat r.sql) | sqlcmd -S PROD-SQL01"),
    ("allow", B, '(cd /tmp && ls); sqlcmd -S PROD-SQL01 -Q "$(cat r.sql)"'),
    ("allow", B, 'sqlcmd -S PROD-SQL01 -Q "$(cat "a (1).sql")"'),
    ("allow", B, 'bash apos.sh u.sql'),
    ("allow", B, 'bash test.sh "should update users"'),
    ("allow", B, "bash test.sh 'Update page: done'"),
    ("allow", B, 'bash test.sh "create user form"'),
    ("deny", B, 'cat *.sql | sqlcmd -S PROD-SQL01'),
    ("deny", B, 'f=u.sql; sqlcmd -S PROD-SQL01 -Q "$(cat "$f")"'),
    ("deny", B, 'for f in r.sql u.sql; do cat "$f"; done | sqlcmd -S PROD-SQL01'),
    ("deny", PS, "$path = 'u.sql'; $q = Get-Content $path -Raw; Invoke-Sqlcmd -ServerInstance PROD-SQL01 -Query $q"),
    ("deny", B, 'cat u.sql | docker exec -i c /opt/mssql-tools/bin/sqlcmd -S PROD-SQL01'),
    ("deny", B, 'cat u.sql | kubectl exec -i pod -- sqlcmd -S PROD-SQL01'),
    ("deny", B, 'cat u.sql | sqlcmd -S PROD-SQL01 -i /dev/stdin'),
    ("deny", B, 'q=$(cat u.sql); echo "$q" | sqlcmd -S PROD-SQL01'),
    ("deny", B, 'echo "$(cat u.sql)" | sqlcmd -S PROD-SQL01'),
    ("deny", B, 'sqlcmd -S PROD-SQL01 <<EOF\n$(cat u.sql)\nEOF'),
    ("deny", B, 'q=$(cat u.sql)\nsqlcmd -S PROD-SQL01 <<EOF\n$q\nEOF'),
    ("deny", B, '{ cat u.sql; echo GO; } | sqlcmd -S PROD-SQL01'),
    ("deny", B, '(echo x; cat u.sql) | sqlcmd -S PROD-SQL01'),
    ("deny", B, 'time cat u.sql | sqlcmd -S PROD-SQL01'),
    ("deny", B, 'if cat u.sql | sqlcmd -S PROD-SQL01; then echo ok; fi'),
    ("deny", B, 'cat r.sql "$D/u.sql" | sqlcmd -S PROD-SQL01'),
    ("deny", B, 'grep -v GO u.sql | sqlcmd -S PROD-SQL01'),
    ("deny", PS, '$q = Get-Content u.sql -Raw; $q | sqlcmd -S PROD-SQL01'),
    ("deny", PS, '$Sql = Get-Content u.sql -Raw; Invoke-Sqlcmd -ServerInstance PROD-SQL01 -Query $sql'),
    ("deny", PS, '[string]$q = Get-Content u.sql -Raw; Invoke-Sqlcmd -ServerInstance PROD-SQL01 -Query $q'),
    ("deny", PS, "$p = @{ServerInstance='PROD-SQL01'; Query=(Get-Content u.sql -Raw)}; Invoke-Sqlcmd @p"),
    ("deny", PS, 'Get-Content u.sql -Raw | % { Invoke-Sqlcmd -ServerInstance PROD-SQL01 -Query $_ }'),
    ("deny", PS, "Invoke-Sqlcmd -ServerInstance PROD-SQL01 -Query (Get-Content (Join-Path $PWD 'u.sql') -Raw)"),
    ("deny", B, "bash -c './w1.sh u.sql'"),
    ("deny", B, "bash -lc 'cd . && ./w1.sh u.sql'"),
    ("deny", B, 'out=$(./w1.sh u.sql)'),
    ("deny", B, 'out="$(./w1.sh u.sql)"'),
    ("deny", B, 'if ./w1.sh u.sql; then echo ok; fi'),
    ("deny", PS, 'bash.exe w1.sh u.sql'),
    ("deny", PS, 'wsl.exe ./w1.sh u.sql'),
    ("deny", B, "echo 'DELETE FROM dbo.Users' | bash w.sh"),
    ("deny", B, "bash w.sh <<'EOF'\nDELETE FROM dbo.Users\nEOF"),
    ("deny", B, './w.sh -Q "$(cat u.sql)"'),
    ("deny", B, './runsql -Q "DELETE FROM dbo.Users"'),
    ("deny", B, 'cat u.sql | bash w.sh'),
    ("deny", B, 'bash wdef.sh -S PROD-SQL01 -i u.sql'),
    ("allow", B, 'bash wdef.sh -i u.sql'),
    ("deny", B, 'bash apos2.sh u.sql'),
    ("deny", B, 'bash qv.sh "DELETE FROM dbo.Users"'),
    ("allow", B, 'q=$(cat r.sql); echo "$q" | sqlcmd -S PROD-SQL01'),
    ("allow", B, 'cat r.sql | docker exec -i c sqlcmd -S PROD-SQL01'),
    ("allow", B, 'cat servers.txt | while read h; do sqlcmd -S "$h" -Q "SELECT 1"; done'),
    ("allow", PS, "Get-Content servers.txt | % { Invoke-Sqlcmd -ServerInstance $_ -Query 'SELECT 1' }"),
    ("allow", B, 'out=$(./w1.sh r.sql)'),
    ("allow", B, './runsql -Q "SELECT 1"'),
    ("allow", PS, "$p = @{ServerInstance='PROD-SQL01'; Query=(Get-Content r.sql -Raw)}; Invoke-Sqlcmd @p"),
    ("allow", B, 'sqlcmd -S PROD-SQL01 -Q "SELECT 1" -o out.txt; cat out.txt'),
    ("allow", B, "sqlcmd -S PROD-SQL01 -Q 'SELECT 1' | grep -v rows | tee x.txt; cat schema.sql"),
    ("allow", B, 'D=sub; sqlcmd -S PROD-SQL01 -Q "$(cat $D/r.sql)"'),
    ("allow", B, 'cat notes.md | grep sqlcmd'),
    ("allow", B, 'head -50 notes.md | grep -n sqlcmd | head -5'),
    ("allow", B, 'cat notes.md | rg -n sqlcmd'),
    ("allow", B, 'cat gone.sql | grep -v sqlcmd'),
    ("allow", PS, 'Get-Content notes.md | Select-String Invoke-Sqlcmd'),
    ("allow", PS, 'gc notes.md | sls sqlcmd -Context 2'),
    ("deny", B, 'grep sqlcmd notes.md; cat u.sql | sqlcmd -S PROD-SQL01'),
    ("deny", B, 'cat u.sql | grep -v foo | sqlcmd -S PROD-SQL01'),
    ("allow", B, 'f=q.sql\ncat > "$f" <<\'EOF\'\nSELECT 1;\nEOF\ncat "$f" | sqlcmd -S PROD-SQL01'),
    ("deny", B, 'f=q.sql\ncat > "$f" <<\'EOF\'\nDELETE FROM dbo.Users;\nEOF\ncat "$f" | sqlcmd -S PROD-SQL01'),
    ("allow", B, 'tmp=q.sql; echo "SELECT 1" > $tmp; sqlcmd -S PROD-SQL01 -Q "$(cat $tmp)"'),
    ("allow", PS, "$f = 'q.sql'; 'SELECT 1' | Set-Content $f; Invoke-Sqlcmd -ServerInstance PROD-SQL01 -Query (Get-Content $f -Raw)"),
    ("allow", B, './msg.sh "Update billing schema"'),
    ("allow", B, './status.sh "nightly backup database done"'),
    ("allow", B, './check.sh PROD-SQL01 "Update pending"'),
    ("deny", B, './q2.sh PROD-SQL01 "UPDATE dbo.Users SET x = 1"'),
    ("deny", B, './q3.sh PROD-SQL01 "UPDATE dbo.Users SET x = 1"'),
    ("deny", B, './q4.sh PROD-SQL01 "UPDATE dbo.Users SET x = 1"'),
    ("deny", B, './sh.sh PROD-SQL01 "UPDATE dbo.Users SET x = 1"'),
    ("deny", B, './i2.sh PROD-SQL01 u.sql'),
    ("allow", B, './i2.sh PROD-SQL01 r.sql'),
    ("allow", B, './q2.sh PROD-SQL01 "SELECT 1"'),
    ("allow", B, './lint.sh schema.sql'),
    ("allow", B, './dump2.sh schema.sql'),
    ("allow", B, 'D=sub; cd $D && sqlcmd -S PROD-SQL01 -Q "$(cat r.sql)"'),
    ("deny", B, 'D=sub; cd $D && sqlcmd -S PROD-SQL01 -Q "$(cat ../u.sql)"'),
    ("allow", B, 'if [ -d sub ]; then for f in sub/r.sql; do sqlcmd -S PROD-SQL01 -Q "$(cat $f)"; done; fi'),
    ("deny", B, 'if [ -d sub ]; then for f in u.sql; do sqlcmd -S PROD-SQL01 -Q "$(cat $f)"; done; fi'),
    ("allow", PS, "foreach ($f in 'r.sql','r2.sql') { Invoke-Sqlcmd -ServerInstance PROD-SQL01 -Query (Get-Content $f -Raw) }"),
    ("deny", PS, "foreach ($f in 'r.sql','u.sql') { Invoke-Sqlcmd -ServerInstance PROD-SQL01 -Query (Get-Content $f -Raw) }"),
    ("deny", B, 'cat u.sql | docker exec -i c sh -c \'/opt/mssql-tools18/bin/sqlcmd -S localhost -U ro -P "$PW" -C\''),
    ("allow", B, 'cat r.sql | docker exec -i c sh -c \'/opt/mssql-tools18/bin/sqlcmd -S localhost -U ro -P "$PW" -C\''),
    ("deny", B, 'cat u.sql | ssh jump "sqlcmd -S PROD-SQL01"'),
    ("allow", B, 'cat u.sql | ssh jump "sqlcmd -S DEV-SQL01"'),
    ("deny", B, 'echo GO >> u.sql; cat u.sql | sqlcmd -S PROD-SQL01'),
    ("deny", B, "printf '\\nGO\\n' | tee -a u.sql; cat u.sql | sqlcmd -S PROD-SQL01"),
    ("allow", B, 'echo GO >> r.sql; cat r.sql | sqlcmd -S PROD-SQL01'),
    ("allow", B, "echo 'SELECT 1' > n.sql; echo GO >> n.sql; cat n.sql | sqlcmd -S PROD-SQL01"),
    ("allow", B, "echo 'SELECT 1' >> n.sql; cat n.sql | sqlcmd -S PROD-SQL01"),
    ("deny", PS, "Add-Content u.sql 'GO'; gc u.sql -Raw | sqlcmd -S PROD-SQL01"),
    ("allow", PS, "$notes = Get-Content notes.md -Raw; $p = @{ ServerInstance = 'PROD-SQL01'; Query = 'SELECT 1' }; Invoke-Sqlcmd @p; $notes"),
    ("deny", PS, "$q = Get-Content u.sql -Raw; $p = @{ ServerInstance = 'PROD-SQL01'; Query = $q }; Invoke-Sqlcmd @p"),
    ("deny", PS, "$q = Get-Content u.sql -Raw; $p = @{ ServerInstance = 'PROD-SQL01' }; $p.Query = $q; Invoke-Sqlcmd @p"),
    ("deny", PS, "$p = @{ ServerInstance = 'PROD-SQL01'; Query = (Get-Content u.sql -Raw) }; Invoke-Sqlcmd @p"),
]:
    cases.append((_want, f"in a folder: {_cmd[:70]}", _tool, _cmd, None))
    IN_WORK.add(len(cases))


class HookCases(unittest.TestCase):
    """The rule cases. One test per case, so the count shows in the run summary."""

    def test_input_that_is_not_json_fails_open(self):
        # Bad input: the hook lets it through, the same as Claude Code does when
        # the hook breaks.
        p = subprocess.run([sys.executable, str(HOOK)], input=b"not json", capture_output=True,
                           timeout=30, env=hook_env())
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stdout.strip(), b"")


def _make_case(expected, tool, payload, reason_has, cwd):
    def test(self):
        got, reason = run(tool, payload, cwd=cwd)
        self.assertEqual(got, expected, f"got {got}: {reason or '(no reason)'}")
        if reason_has is not None:
            self.assertIn(reason_has.lower(), reason.lower())
    return test


for _n, (_expected, _name, _tool, _payload, _reason_has) in enumerate(cases, 1):
    _slug = re.sub(r"[^a-z0-9]+", "_", _name.lower()).strip("_")[:60]
    _test = _make_case(_expected, _tool, _payload, _reason_has, WORK if _n in IN_WORK else T)
    _test.__doc__ = f"{_expected}: {_name}"
    setattr(HookCases, f"test_{_n:03d}_{_expected}_{_slug}", _test)

CASE_COUNT = len(cases) + 1  # the cases above plus the not-JSON one


class Speed(unittest.TestCase):
    # The hook has a 10 second timeout, and Claude Code runs the command when it ends.
    def test_long_line_and_many_connections(self):
        code = (f"import pyodbc\n{ODBC_COPY}rows = [" + "(1, 'for x in y', 2)," * 10000 + "]\n"
                + "c = pyodbc.connect(cs)\n" * 2000 + f"c.execute('{UPD}')")
        start = time.monotonic()
        self.assertEqual(run("Bash", py(code))[0], "allow")
        self.assertEqual(run("Bash", "uv " + "-a b " * 5000 + f"run {TG}/del_prod.py")[0], "deny")
        self.assertLess(time.monotonic() - start, 5)

    def test_many_files_without_i(self):
        start = time.monotonic()
        for command in (f"sqlcmd -S {P} -Q '" + "$(< " * 30000 + "'", f"sqlcmd -S {P} -Q " + "$(cat '" * 20000,
                        "( " * 3000 + "cat r.sql" + " )" * 3000 + f" | sqlcmd -S {P}", "x.sh & " * 4000):
            self.assertNotEqual(run("Bash", command, cwd=WORK)[0], "error")
        self.assertLess(time.monotonic() - start, 10)

    def test_repeated_text(self):
        prod = f"\nsqlcmd -S {P} -E -Q \"{UPD}\""
        code = f"\npython -c \"import pyodbc; c = pyodbc.connect('SERVER={P}'); c.execute('{UPD}')\""
        for name, text in {
            "a=b;": "a=b;" * 50000 + prod,
            "blank lines": "\n" * 50000 + code,
            "a=' ;": "a=' ;" * 40000 + prod,
            ".set(": "x.set(host='a', (" * 4000 + code,
            "spaces after a string": py(f"import pyodbc\ncs = 'SERVER={C}'" + " " * 100000) + code,
            "Server=a' if": "Server=a' if " * 8000 + code,
            "connect(": "pymssql.connect(server='x', (" * 4000 + code,
            "create_engine(": "e = create_engine(creator=x, " * 2000 + code,
            "to_sql('t', l)": py("import pyodbc, sqlite3\nl = sqlite3.connect('x')\n" + "df.to_sql('t', l)\n" * 8000) + code,
            "to_sql(": "df.to_sql('t', l, " * 4000 + code,
            "SELECT": f"sqlcmd -S {P} -Q \"" + "SELECT a FROM #t; " * 20000 + UPD + '"',
            "\\n": f"sqlcmd -S {P} -Q \"" + r"SELECT a\nFROM #t;\n" * 20000 + UPD + '"',
            "\\n without a space": f"sqlcmd -S {P} -Q \"" + r"\n" * 200000 + UPD + '"',
        }.items():
            with self.subTest(name):
                start = time.monotonic()
                self.assertEqual(run("Bash", text)[0], "deny")
                self.assertLess(time.monotonic() - start, 4)


class KnownGaps(unittest.TestCase):
    """Writes the hook can't see. Not rule cases, so they assert nothing about the answer."""

    def test_gaps_run_without_a_hook_error(self):
        for name, tool, payload in misses:
            got, reason = run(tool, payload)
            self.assertIn(got, ("allow", "deny"), f"{name}: {reason}")


class CopyServerConfig(unittest.TestCase):
    """Where the copy servers come from."""

    CREATE = "CREATE INDEX r ON dbo.Users (Reputation);"

    def setUp(self):
        self._dirs = []

    def tearDown(self):
        for d in self._dirs:
            shutil.rmtree(d, ignore_errors=True)

    def project(self, text=None):
        """A temp project dir. text is the project file's content, or None for no file."""
        d = tempfile.mkdtemp(prefix="guardcfg_")
        self._dirs.append(d)
        if text is not None:
            os.makedirs(os.path.join(d, ".claude"))
            with open(os.path.join(d, ".claude", "sqlserver-write-guard.json"), "w", encoding="utf-8") as f:
                f.write(text)
        return d

    def sql(self, server, statement=None):
        return f'sqlcmd -S {server} -E -C -Q "{statement or self.CREATE}"'

    def decide(self, server, project, option=None, statement=None, proc_cwd=None):
        return run(B, self.sql(server, statement), project=project, option=option, proc_cwd=proc_cwd)

    def scripts(self):
        """A folder with perflock, u.sql (an UPDATE), and scripts that get their server in different ways."""
        d = self.project()
        for name, text in {
            "perflock": '#!/bin/bash\nexec "$@"\n', "u.sql": "UPDATE dbo.Users SET x = 1;\n", "r.sql": "SELECT 1;\n",
            "drop.sql": "SHUTDOWN;\n", "connect.sql": f":connect {P}\nUPDATE dbo.Users SET x = 1;\n",
            "env.sh": 'source ~/.config/x.env\nsqlcmd -S "$SERVER" "$@"\n',
            "arg.sh": 'SERVER="$1"\nsqlcmd -S "$SERVER" -i "$2"\n', "first.sh": 'sqlcmd -S "$1" -i "$2"\n',
            "none.sh": 'source ~/.config/x.env\nsqlcmd "$@"\n',
            "both.sh": f'sqlcmd -S "$SERVER" -i "$1"\nsqlcmd -S {P} -i "$1"\n',
        }.items():
            with open(os.path.join(d, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        return d.replace("\\", "/")

    def test_a_script_next_to_its_launcher(self):
        d = self.scripts()
        for cmd in ("perflock env.sh -i {d}/FILE", "perflock 3 env.sh -i {d}/FILE", "perflock bash env.sh -i {d}/FILE",
                    "perflock first.sh x {d}/FILE > out.txt"):
            cmd = "{d}/" + cmd
            for file, want in (("u.sql", "deny"), ("r.sql", "allow")):
                with self.subTest(cmd=cmd, file=file):
                    self.assertEqual(run(B, cmd.format(d=d).replace("FILE", file))[0], want)
        self.assertEqual(run(B, "./perflock env.sh -i u.sql", cwd=d)[0], "deny")

    def test_copy_scripts(self):
        d = self.scripts()
        names = ["env.sh", "arg.sh", "first.sh", "none.sh", "both.sh"]
        in_file = self.project(json.dumps({"copy_servers": [C], "copy_scripts": [f"{d}/{n}" for n in names]}))
        for cmd, want in (
            ("{d}/perflock env.sh -i {d}/u.sql", "allow"), ("bash {d}/env.sh -i {d}/u.sql", "allow"),
            ("bash {d}/none.sh -i {d}/u.sql", "allow"), (f"bash {{d}}/env.sh -S {C} -i {{d}}/u.sql", "allow"),
            ("bash {d}/env.sh -i {d}/drop.sql", "deny"), ("bash {d}/env.sh -i {d}/connect.sql", "deny"),
            (f"SERVER={P} bash {{d}}/env.sh -i {{d}}/u.sql", "deny"),
            (f"export SQLCMDSERVER={P}; bash {{d}}/none.sh -i {{d}}/u.sql", "deny"),
            (f"bash {{d}}/env.sh -S {P} -i {{d}}/u.sql", "deny"), (f"bash {{d}}/none.sh --server {P} -i {{d}}/u.sql", "deny"),
            (f"bash {{d}}/arg.sh {P} {{d}}/u.sql", "deny"), (f"bash {{d}}/first.sh {P} {{d}}/u.sql", "deny"),
            ("bash {d}/both.sh {d}/u.sql", "deny"),
            (f"bash {{d}}/env.sh -i {{d}}/u.sql && sqlcmd -S {P} -i {{d}}/u.sql", "deny"),
        ):
            with self.subTest(cmd=cmd):
                self.assertEqual(run(B, cmd.format(d=d), project=in_file)[0], want)
        # Not listed, and a relative path, which starts from the project.
        cmd = f"bash {d}/env.sh -i {d}/u.sql"
        self.assertEqual(run(B, cmd)[0], "deny")
        os.makedirs(os.path.join(d, ".claude"))
        with open(os.path.join(d, ".claude", "sqlserver-write-guard.json"), "w", encoding="utf-8") as f:
            f.write('{"copy_servers": [], "copy_scripts": ["env.sh"]}')
        self.assertEqual(run(B, cmd, project=d)[0], "allow")

    def test_copy_scripts_setting(self):
        d, empty = self.scripts(), self.project()
        cmd = f"bash {d}/env.sh -i {d}/u.sql"
        self.assertEqual(run(B, cmd, project=empty, scripts=f"{d}/arg.sh, {d}/env.sh")[0], "allow")
        self.assertEqual(run(B, cmd, project=empty, scripts="")[0], "deny")
        got, reason = run(B, cmd, project=empty, scripts=f"{d}/env.sh,env.sh")
        self.assertEqual(got, "deny")
        self.assertIn("'env.sh', which is not the full path", reason)
        # A project file wins, even when it lists no scripts.
        self.assertEqual(run(B, cmd, scripts=f"{d}/env.sh")[0], "deny")

    def test_project_file_wins_over_the_plugin_setting(self):
        d = self.project('{"copy_servers": ["DEV-SQL01"]}')
        # The setting names the other server. The file still decides.
        self.assertEqual(self.decide(C, d, option=P)[0], "allow")
        got, reason = self.decide(P, d, option=P)
        self.assertEqual(got, "deny")
        self.assertIn("only allowed on the copy (DEV-SQL01)", reason)

    def test_empty_project_list_blocks_writes_on_every_server(self):
        d = self.project('{"copy_servers": []}')
        # A file with an empty list still wins over a setting that names a copy.
        for server in (C, P):
            got, reason = self.decide(server, d, option=C)
            self.assertEqual(got, "deny", server)
            self.assertIn("no copy server is named", reason)
            # The message speaks to the person and does not hand Claude the JSON to write.
            self.assertIn("Only a person names the copy", reason)
            self.assertNotIn("To name one", reason)
            self.assertNotIn('{"copy_servers"', reason)

    def test_empty_list_still_allows_reads(self):
        d = self.project('{"copy_servers": []}')
        self.assertEqual(self.decide(P, d, statement="SELECT 1;")[0], "allow")
        self.assertEqual(self.decide(C, d, statement="SELECT 1;")[0], "allow")

    def test_never_rules_still_apply_to_the_copy(self):
        d = self.project('{"copy_servers": ["DEV-SQL01"]}')
        got, reason = self.decide(C, d, statement="RECONFIGURE;")
        self.assertEqual(got, "deny")
        self.assertIn("never", reason)

    def test_missing_file_falls_back_to_the_plugin_setting(self):
        d = self.project(None)
        self.assertEqual(self.decide(C, d, option=C)[0], "allow")
        got, reason = self.decide(P, d, option=C)
        self.assertEqual(got, "deny")
        self.assertIn("only allowed on the copy (DEV-SQL01)", reason)

    def test_missing_file_and_no_setting_blocks_writes_on_every_server(self):
        d = self.project(None)
        for option in (None, ""):
            for server in (C, P):
                got, reason = self.decide(server, d, option=option)
                self.assertEqual(got, "deny", f"{server} option={option!r}")
                self.assertIn("no copy server is named", reason)

    def test_the_setting_is_one_string_of_names_separated_by_commas(self):
        d = self.project(None)
        for form in ("DEV-SQL01,DEV-SQL02", "DEV-SQL01, DEV-SQL02", "DEV-SQL01,DEV-SQL02,"):
            for server in ("DEV-SQL01", "DEV-SQL02"):
                self.assertEqual(self.decide(server, d, option=form)[0], "allow", f"{server} in {form!r}")
            self.assertEqual(self.decide(P, d, option=form)[0], "deny", repr(form))

    def test_a_name_with_an_instance_or_a_port_refuses_the_whole_list(self):
        # The hook compares host names only, so SQL01\DEV in the list would make
        # every instance and port on SQL01 the copy. Refuse the list instead.
        bad = ("SQL01\\DEV", "tcp:DEV-SQL01,1433", "\\SQLEXPRESS", ",1433", "tcp:", "DEV-SQL01\\INST1")
        for name in bad:
            d = self.project(json.dumps({"copy_servers": ["DEV-SQL01", name]}))
            for server in ("DEV-SQL01", "SQL01\\DEV", "SQL01\\PROD", '""'):
                got, reason = self.decide(server, d)
                self.assertEqual(got, "deny", f"{name!r} on {server!r}")
                self.assertIn("not a bare host name", reason, name)
                self.assertIn("host names only", reason, name)
                self.assertIn(repr(name), reason, name)
                self.assertIn("no copy server is named", reason, name)

    def test_a_name_that_is_not_a_string_refuses_the_whole_list(self):
        for text in ('{"copy_servers": [null]}', '{"copy_servers": [""]}', '{"copy_servers": ["  "]}',
                     '{"copy_servers": ["DEV-SQL01", 5]}'):
            d = self.project(text)
            got, reason = self.decide(C, d)
            self.assertEqual(got, "deny", text)
            self.assertIn("not a bare host name", reason, text)

    def test_a_bad_name_in_the_setting_refuses_the_list_too(self):
        d = self.project(None)
        for option in ("DEV-SQL01,SQL01\\DEV", "SQL01\\DEV", "tcp:DEV-SQL01"):
            for server in (C, "SQL01\\PROD"):
                got, reason = self.decide(server, d, option=option)
                self.assertEqual(got, "deny", f"{server} option={option!r}")
                self.assertIn("not a bare host name", reason)
        # A port typed the way it is typed after -S splits on the comma into a
        # name and a number. The number is a port, so the whole list is refused.
        for option in ("localhost,1433", "DEV-SQL01,1433"):
            for server in (option, option.split(",")[0] + ",1434", P):
                got, reason = self.decide(server, d, option=option)
                self.assertEqual(got, "deny", f"{server} option={option!r}")
                self.assertIn("'1433'", reason)
                self.assertIn("port isn't allowed", reason)
                self.assertIn("separated by commas", reason)
        # A read is still fine.
        self.assertEqual(self.decide(P, d, option="SQL01\\DEV", statement="SELECT 1;")[0], "allow")

    def test_a_bare_host_name_in_any_case_still_works(self):
        d = self.project('{"copy_servers": [" Dev-Sql01 ", "localhost"]}')
        self.assertEqual(self.decide(C, d)[0], "allow")
        self.assertEqual(self.decide("localhost,1434", d)[0], "allow")
        self.assertEqual(self.decide(P, d)[0], "deny")

    def test_names_compare_the_way_the_hook_compares_them(self):
        d = self.project('{"copy_servers": ["dev-sql01"]}')
        self.assertEqual(self.decide("tcp:DEV-SQL01,1433", d)[0], "allow")
        self.assertEqual(self.decide("dev-sql01\\INST1", d)[0], "allow")
        self.assertEqual(self.decide(P, d)[0], "deny")

    def test_a_project_file_that_cannot_be_read_blocks_writes(self):
        # Falling back to the setting here could allow writes on a server the
        # project file was meant to exclude. Empty is the safe reading.
        for text in ("{not json", '{"copy_servers": "DEV-SQL01"}', "{}"):
            d = self.project(text)
            got, reason = self.decide(C, d, option=C)
            self.assertEqual(got, "deny", text)
            self.assertIn("no copy server is named", reason, text)
        got, reason = self.decide(C, self.project("{not json"))
        self.assertIn("couldn't be read", reason)

    def test_project_dir_falls_back_to_the_working_directory(self):
        d = self.project('{"copy_servers": ["PROD-SQL01"]}')
        # No CLAUDE_PROJECT_DIR, so the file is looked for in the hook's cwd.
        self.assertEqual(self.decide(P, None, proc_cwd=d)[0], "allow")
        self.assertEqual(self.decide(C, None, proc_cwd=d)[0], "deny")

    def test_mcp_tool_uses_the_same_copy_servers(self):
        d = self.project('{"copy_servers": ["DEV-SQL01"]}')
        tool_input = {"query": self.CREATE, "server": C}
        self.assertEqual(run("mcp__some-sql__run_query", tool_input, project=d)[0], "allow")
        self.assertEqual(run("mcp__some-sql__run_query", dict(tool_input, server=P), project=d)[0], "deny")


def find_bash():
    if os.name == "nt":
        for p in (r"C:\Program Files\Git\bin\bash.exe", r"C:\Program Files (x86)\Git\bin\bash.exe"):
            if os.path.exists(p):
                return p
        return None  # the bash on PATH is usually WSL, which can't run these commands
    return shutil.which("bash")


def hook_command(event):
    with open(HOOKS_JSON, encoding="utf-8") as f:
        return json.load(f)["hooks"][event][0]["hooks"][0]["command"]


class Wiring(unittest.TestCase):
    def test_hooks_json_has_the_shape_claude_code_expects(self):
        with open(HOOKS_JSON, encoding="utf-8") as f:
            hooks = json.load(f)["hooks"]
        entry = hooks["PreToolUse"][0]
        self.assertEqual(entry["matcher"], "Bash|PowerShell|mcp__.*")
        self.assertEqual(entry["hooks"][0]["type"], "command")
        self.assertEqual(entry["hooks"][0]["timeout"], 10)
        self.assertIn("${CLAUDE_PLUGIN_ROOT}", entry["hooks"][0]["command"])
        self.assertIn("SessionStart", hooks)

    def test_userconfig_declares_a_plain_empty_string(self):
        with open(PLUGIN / ".claude-plugin" / "plugin.json", encoding="utf-8") as f:
            option = json.load(f)["userConfig"]["copy_servers"]
        self.assertEqual((option["type"], option.get("multiple"), option["default"]), ("string", None, ""))

    def run_command(self, event, stdin, env_extra, path=None):
        bash = find_bash()
        if not bash:
            raise unittest.SkipTest("bash not found")
        env = hook_env(PROJECT)
        env["CLAUDE_PLUGIN_ROOT"] = PLUGIN.as_posix()
        env["PATH"] = path or (os.path.dirname(sys.executable) + os.pathsep + env.get("PATH", ""))
        env.update(env_extra)
        return subprocess.run([bash, "-c", hook_command(event)], input=stdin, capture_output=True,
                              timeout=60, env=env)

    def test_the_pretooluse_command_runs_the_hook_and_denies(self):
        data = json.dumps({"tool_name": "Bash", "tool_input": {"command": "echo sqlcmd RECONFIGURE"},
                           "cwd": T}).encode("utf-8")
        p = self.run_command("PreToolUse", data, {})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(decode(p)[0], "deny")

    def run_with_failing_python(self, failing, stdout_text, old=False):
        """Run the PreToolUse command with a failing interpreter first on PATH.

        failing is "python" or "python3". The fake prints stdout_text to stdout
        (or nothing) and its own text to stderr, then exits 49. With old=True it
        is an interpreter that starts but fails the version test: it exits 0 for
        -c "" and 1 for everything else. A shim named for the other interpreter
        sits in front of the real one and logs each run, so the test can count
        how often the hook ran.
        """
        if os.name == "nt" and not find_bash():
            raise unittest.SkipTest("bash not found")
        working = "python3" if failing == "python" else "python"
        tmp = tempfile.mkdtemp(prefix="guardfake_")
        self.addCleanup(shutil.rmtree, tmp, True)
        log = os.path.join(tmp, "python-runs.log")
        fake = os.path.join(tmp, failing)
        with open(fake, "w", newline="\n") as f:
            f.write("#!/bin/sh\n")
            if old:
                f.write('[ "$1" = "-c" ] && [ -z "$2" ] && exit 0\nexit 1\n')
            else:
                if stdout_text:
                    f.write(f"echo '{stdout_text}'\n")
                f.write("echo 'Python was not found' >&2\nexit 49\n")
        shim = os.path.join(tmp, working)
        with open(shim, "w", newline="\n") as f:
            f.write(f"#!/bin/sh\necho \"$@\" >> '{pathlib.Path(log).as_posix()}'\n"
                    f"exec '{pathlib.Path(sys.executable).as_posix()}' \"$@\"\n")
        os.chmod(fake, 0o755)
        os.chmod(shim, 0o755)
        data = json.dumps({"tool_name": "Bash", "tool_input": {"command": "echo sqlcmd RECONFIGURE"},
                           "cwd": T}).encode("utf-8")
        path = tmp + os.pathsep + os.path.dirname(sys.executable) + os.pathsep + os.environ.get("PATH", "")
        env_extra = {}
        if os.name == "nt":
            # Git's bash.exe puts $HOME/bin ahead of PATH. A machine with its own python3 there
            # (a shim over the Store alias, say) would run in place of the one in tmp. An empty
            # HOME keeps the shim in tmp first, the same case as on a machine without that file.
            home = os.path.join(tmp, "home")
            os.mkdir(home)
            env_extra["HOME"] = home
        p = self.run_command("PreToolUse", data, env_extra, path=path)
        with open(log, encoding="utf-8") as f:
            runs = [line for line in f if "block_sql_writes.py" in line]
        return p, runs

    def assert_one_deny_and_one_run(self, p, runs):
        self.assertEqual(p.returncode, 0, p.stderr)
        # stdout is exactly one JSON object, a deny.
        self.assertEqual(json.loads(p.stdout.decode("utf-8"))["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(len(runs), 1, runs)

    def test_a_python3_that_fails_on_stderr_does_not_reach_the_hook(self):
        # python is tried first, so a failing python3 behind it is never run.
        self.assert_one_deny_and_one_run(*self.run_with_failing_python("python3", ""))

    def test_a_python3_that_prints_to_stdout_and_fails_still_gives_one_json_object(self):
        self.assert_one_deny_and_one_run(
            *self.run_with_failing_python("python3", "Python was not found; run without arguments to install"))

    def test_a_python_that_fails_on_stderr_falls_through_to_python3_once(self):
        self.assert_one_deny_and_one_run(*self.run_with_failing_python("python", ""))

    def test_a_python_that_prints_to_stdout_and_fails_still_gives_one_json_object(self):
        # The Microsoft Store stub may print its text to stdout. Its text must not
        # reach Claude Code ahead of the decision.
        self.assert_one_deny_and_one_run(
            *self.run_with_failing_python("python", "Python was not found; run without arguments to install"))

    def test_a_python_that_is_too_old_falls_through_to_python3_once(self):
        # A python that starts but fails the version test must not run the hook,
        # which would exit 1 with no decision and let the call through.
        self.assert_one_deny_and_one_run(*self.run_with_failing_python("python", "", old=True))

    def test_the_pretooluse_command_allows_a_read(self):
        data = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}, "cwd": T}).encode()
        p = self.run_command("PreToolUse", data, {})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), b"")

    def test_sessionstart_is_quiet_when_python_works(self):
        p = self.run_command("SessionStart", b"{}", {})
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(p.stdout.strip(), b"")

    def test_sessionstart_warns_when_there_is_no_python(self):
        bash = find_bash()
        if not bash:
            self.skipTest("bash not found")
        tmp = tempfile.mkdtemp(prefix="guardpath_")
        self.addCleanup(shutil.rmtree, tmp, True)
        if os.name == "nt":
            path = "/usr/bin"  # Git Bash's own tools, no python
        else:
            os.symlink(shutil.which("cat"), os.path.join(tmp, "cat"))
            path = tmp
        p = self.run_command("SessionStart", b"{}", {}, path=path)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = json.loads(p.stdout.decode("utf-8"))
        self.assertIn("OFF", out["systemMessage"])
        self.assertEqual(out["hookSpecificOutput"]["hookEventName"], "SessionStart")
        self.assertIn("not being checked", out["hookSpecificOutput"]["additionalContext"])


if __name__ == "__main__":
    unittest.main(verbosity=1)
