#!/usr/bin/env python
# PreToolUse hook: blocks SQL that writes or changes settings, unless it's aimed
# at the copy. Some things are blocked everywhere, copy included.
#
# This is a seatbelt. The login is the lock. A clever enough command can get
# past a regex (dynamic SQL built from pieces, a procedure that writes, SQL that
# a script builds and pipes in, a linked server). Nothing gets past a permission
# the login doesn't have.
#
# The sqlserver-write-guard plugin wires it up as a PreToolUse hook (see
# hooks/hooks.json). Claude Code sends the tool call as JSON on stdin. Printing
# a "deny" decision stops the call, and Claude sees the reason.
#
# It fails open. If python isn't on the path, or the hook times out, Claude Code
# runs the command anyway. The plugin's SessionStart hook warns when there is no
# usable python. Run tests/test_sqlserver_write_guard.py after every change.
# To see it's wired up in a live session, have the agent run
#     echo sqlcmd RECONFIGURE
# The hook blocks it. If it prints, the hook isn't running. If the hook itself
# hits an error on a command, it blocks that command.
#
# Which servers count as the copy is the one thing the plugin adds. See
# load_copy_servers() below. Nothing else in the rules changed.
#
# It only looks at commands that send SQL: sqlcmd, osql, Invoke-Sqlcmd,
# Invoke-Sqlcmd2, dbatools commands, and MCP tools with a query or sql field.
# It reads the .sql files those commands point at (-i, -InputFile, -File, <),
# and the :r files inside them. If it can't read one, it blocks, unless the
# same command writes that file from text in the command (a heredoc, echo >,
# Set-Content). Then the SQL is in the command, and it checks that.
#
# Each sqlcmd (or Invoke-Sqlcmd, or dbatools command) in a command needs its
# own server. One with no server goes to whatever the default is, so it counts
# as prod.
#
# dbatools commands that only read (Get-, Test-, Find-, and so on) are fine.
# Other dbatools commands count as changes, so they only run on the copy. The
# ones that change logins, settings, or backups, or kill sessions, never run.
#
# It also looks at code that opens its own connection through a driver:
# System.Data.SqlClient, Microsoft.Data.SqlClient, ODBC and OLE DB in
# PowerShell, and pyodbc, pymssql and mssql_python in Python. That covers code
# written inline in the command, and a .ps1 or .py file that the command runs.
# Each connection string's Server= (or Data Source=, Address=) is one call. A
# server it can't read as a literal counts as prod. That includes a variable,
# unless every value the command gives that variable is a literal (an
# assignment, or a foreach over a list). A driver with no connection string it
# can find counts as prod too.
#
# It doesn't look at bcp in, or anything else not on those lists. The login is
# the lock.
#
# It doesn't strip strings or comments first. That means a comment that says
# DROP gets blocked. That's fine. Stripping is how you get fooled by quotes.
# Strings get blocked the same way: HAS_PERMS_BY_NAME(NULL, NULL,
# 'BACKUP DATABASE'), LIKE N'%UPDATE dbo.Users%', and command = N'UPDATE
# STATISTICS' all look like the real thing. Rewrite the search
# (LIKE N'%UPDATE%dbo.Users%' gets through), or run that one yourself.
import collections
import functools, glob, sys, json, re, os, shutil, subprocess, tempfile

# Blocked everywhere, copy included.
NEVER = [
    (r"\bSHUTDOWN\b", "shutting down the server"),
    (r"\b(?:Stop|Start|Restart)-DbaService\b", "stopping or starting SQL Server"),
    (r"\bKILL\s+[\d@']|\bStop-DbaProcess\b", "killing a session"),
    (r"\bRECONFIGURE\b", "changing server settings"),
    # Reading is fine: sp_configure, or sp_configure 'name'. A second value is a change.
    # It skips 'quoted names' and stops at a double quote, so -Q "..." -s "," doesn't count.
    (r"\bsp_configure\b(?:[^;\r\n\"']|'[^'\r\n]*')*?(?:,|@configvalue)", "changing server settings"),
    (r"\b(?:Set|Reset)-DbaSpConfigure\b|\bSet-DbaMax(?:Memory|Dop)\b|\b(?:Enable|Disable)-DbaTraceFlag\b",
     "changing server settings"),
    (r"\bxp_cmdshell\b|^[ \t]*:?!!", "running operating system commands"),
    (r"\bDBCC\s+(?:SHRINK\w*|WRITEPAGE|TRACEON|TRACEOFF)\b|\bInvoke-DbaDbShrink\b",
     "a DBCC command that changes things"),
    (r"\b(?:BACKUP|RESTORE)\s+(?:DATABASE|LOG)\b|\b(?:Backup|Restore)-Dba\w+", "a backup or restore"),
    (r"\b(?:GRANT|REVOKE|DENY)\s+\w|\b(?:Grant|Revoke|Deny)-Dba\w+", "changing permissions"),
    (r"\b(?:CREATE|ALTER|DROP)\s+(?:LOGIN|USER|ROLE|SERVER|DATABASE|CREDENTIAL|ENDPOINT|AVAILABILITY)\b"
     r"|\b(?:New|Remove|Set|Rename|Add|Copy|Repair|Sync)-Dba(?:Login|DbUser|DbRole\w*|ServerRole\w*"
     r"|Credential|Endpoint|LinkedServer\w*|Database|DbRecoveryModel|DbState|DbCompatibility|DbOwner)\b",
     "changing logins, users, roles, databases, or server settings"),
    (r"\bsp_(?:addlogin|droplogin|grantlogin|revokelogin|adduser|dropuser|addrole|droprole"
     r"|addrolemember|droprolemember|addsrvrolemember|dropsrvrolemember|addlinkedserver"
     r"|addlinkedsrvlogin|dropserver|password|change_users_login)\b",
     "changing logins, users, or roles"),
]

# Blocked unless every server in the command is the copy.
# Temp tables and table variables are fine anywhere.
# (?![\s#@]) instead of (?![#@]): otherwise \s+ gives back a space, and
# "INTO  #t" or "INTO" + newline + "#t" looks like a real table.
NOT_ON_PROD = [
    (r"\bINSERT\s+(?![\s#@]|INTO\s+[#@])", "INSERT"),
    (r"\bUPDATE\s+(?![\s#@])", "UPDATE"),
    (r"\bDELETE\s+(?![\s#@]|FROM\s+[#@])", "DELETE"),
    (r"\bMERGE\s+(?![\s#@]|INTO\s+[#@]|JOIN\b|UNION\b)", "MERGE"),
    (r"\bTRUNCATE\s+TABLE\s+(?![\s#])", "TRUNCATE"),
    (r"\b(?:CREATE|ALTER|DROP)\s+(?!\s|TABLE\s+(?:IF\s+EXISTS\s+)?#)", "CREATE, ALTER, or DROP"),
    (r"\bINTO\s+(?![\s#@])", "SELECT INTO"),
    (r"\bsp_(?:recompile|updatestats|rename|create_plan_guide|control_plan_guide)\b", "a procedure that changes things"),
    (r"\.to_sql\s*\(|\.WriteToServer\s*\(", "a bulk write from code"),
    (r"\bsp_query_store_(?:force|unforce|remove|reset|set|clear|flush)", "changing Query Store"),
    # Clearing a cache is fine on the copy, for a cold-cache test. On prod every query
    # pays to compile and read from disk again. Before the dbatools line, so the reason names it.
    (r"\bDBCC\s+(?:FREEPROCCACHE|DROPCLEANBUFFERS|FREESYSTEMCACHE|FREESESSIONCACHE)\b"
     r"|\bClear-DbaPlanCache\b|\bInvoke-DbaDbcc(?:Free|DropCleanBuffer)\w*", "clearing a cache"),
    (r"\b(?!(?:Get|Test|Find|Measure|Compare|Export|Select|Show|Watch|Read|Resolve|Format"
     r"|ConvertTo|ConvertFrom|Connect|Disconnect)-Dba|Invoke-Dba(?:Query|DiagnosticQuery|WhoIsActive)\b)"
     r"[a-z]+-Dba\w+", "a dbatools command that changes things"),
]
FLAGS = re.IGNORECASE | re.MULTILINE
# INTO writes to a table only after one of these words. Without one, "into a cell" in a
# comment or a message is English. It's a separate search, not one pattern that runs from
# SELECT to INTO, because that takes over 10 seconds on a long script, and then the hook
# fails open. There's no \b in front, because "\nSELECT" in Python source has an n there.
# Select-Object and Write-Output are PowerShell. OUTPUT ... INTO writes too.
WRITES_INTO = re.compile(r"SELECT(?!\w|-(?:Object|String|Xml|Dba\w+)\b)|(?:INSERT|MERGE)(?![\w(])"
                         r"|(?<!-)OUTPUT(?![\w:).,;])", re.IGNORECASE)
# Whitespace the way source code spells it: \n in Python, `n in PowerShell. "\nUPDATE" has an n
# before the U, so \bUPDATE misses it, and "UPDATE\ndbo.t" has no space for \s to find.
ESCAPED_SPACE = re.compile(r"\\(?:[nrtvf]|x(?:0[9a-dA-D]|20)|u00(?:0[9a-dA-D]|20))|`(?:[nrtvf]|u\{(?:0*[9a-dA-D]|0*20)\})")
SQL_WORD = re.compile(r"(?:SHUTDOWN|KILL|RECONFIGURE|DBCC|BACKUP|RESTORE|GRANT|REVOKE|DENY|CREATE|ALTER|DROP|INSERT"
                      r"|UPDATE|DELETE|MERGE|TRUNCATE|INTO|sp_\w+|xp_\w+)\b", re.IGNORECASE)
# C:\x, .\x, or a backslash that starts no escape: db\update.
PATH_PART = re.compile(r"[:.][\\/]|\\(?![nrtvf]|x\d|u00)\w")

SENDS_SQL = re.compile(r"\b(?:sqlcmd|osql|Invoke-Sqlcmd2?|[a-z]+-Dba\w+)\b", re.IGNORECASE)
SQLCMD_TOOL = re.compile(r"^(?:sqlcmd|osql)(?:\.exe)?$", re.IGNORECASE)
PS_TOOL = re.compile(r"^(?:Invoke-Sqlcmd2?|[a-z]+-Dba\w+)$", re.IGNORECASE)
# sqlcmd flags are case-sensitive (-U is the login, -u is Unicode output).
# PowerShell parameter names aren't.
SA_LOGIN = re.compile(
    r"(?:(?<!\S)-U[\s=:]*|(?<!\S)(?i:--user-name|-Username|-SqlCredential|-Credential)[\s=:]+)"
    r"['\"]?(?i:sa)['\"]?(?=[\s;|&)]|$)"
    r"|(?i:\b(?:User\s*ID|UID|SQLCMDUSER)\s*=\s*['\"]?sa['\"]?(?=[\s;|&)'\"]|$))"
    r"|(?i:[(,]\s*user(?:name)?\s*=\s*['\"]sa['\"])|(?i:\bmssql(?:\+\w+)?://sa[:@])")
CONNECT = re.compile(r"^[ \t]*:connect\s+(\"[^\"]+\"|'[^']+'|[^\s;|&\"']+)", FLAGS)
INCLUDE = re.compile(r"^[ \t]*:r[ \t]+(\"[^\"\r\n]+\"|'[^'\r\n]+'|[^\s;|&]+)", FLAGS)
HEREDOC = re.compile(r"(?<!<)<<(?!<)(-?)[ \t]*(['\"]?)([A-Za-z_]\w*)\2")
HERESTRING = re.compile(r"@(['\"])[ \t]*\r?\n(.*?)\r?\n\1@", re.DOTALL)
# Code that opens its own connection: .NET drivers in PowerShell, Python drivers.
DRIVER = re.compile(r"\b(?:System\.Data\.SqlClient|Microsoft\.Data\.SqlClient|SqlConnection|SqlCommand"
                    r"|System\.Data\.Odbc|OdbcConnection|System\.Data\.OleDb|OleDbConnection"
                    r"|pyodbc|pymssql|mssql_python|mssql\+\w+|mssql(?=://))\b", re.IGNORECASE)
# The server in a connection string. One match is one call.
# Not $server = or $b.Server =, which are code, not a connection string.
CONN_SERVER = re.compile(r"(?<![\w$.-])(?:Server|Data\s+Source|Address|Addr|Network\s+Address)\s*=\s*"
                         r"([^;'\"\r\n]*)", re.IGNORECASE)
# The host in a SQLAlchemy URL: mssql+pyodbc://user:pw@HOST:1433/db.
URL_SERVER = re.compile(r"\bmssql(?:\+\w+)?://(?:[^@/\s'\"]*@)?([^/:?\s'\"]*)", re.IGNORECASE)
# A URL that code connects with, not one that prose names: it starts a string, or
# follows an =, an option (--url) or a script name.
URL_USED = re.compile(r"(?:['\"=]\s{0,20}|(?:\s--?[\w-]{1,40}|\.py)[ \t]{1,20})mssql(?:\+\w+)?://", re.IGNORECASE)
# The host given as an argument: pymssql.connect(server='X'), URL.create(..., host='X').
HOST_CALL = re.compile(r"(?:\b(?:pymssql|pyodbc|mssql_python)\s*\.\s*connect|\bURL\s*\.\s*create|(?P<set>\.\s*set))\s*\(", re.IGNORECASE)
HOST_ARG = re.compile(r"(?P<text>'[^']*'|\"[^\"]*\")|\b(?:server|host)\s*=(?!=)\s*(?:'(?P<a>[^']*)'|\"(?P<b>[^\"]*)\")(?=\s*(?:,|#|\Z))|\b(?:server|host)\s*=(?!=)|\*\*", re.IGNORECASE)
_PLAIN = r"[^()'\"]|'[^']*'|\"[^\"]*\""
ARGS = re.compile(rf"(?:{_PLAIN}|\((?:{_PLAIN})*\))*(?=\))")
# What stands before a literal that is only the fallback: environ.get('X', 'Server=...'), x or 'Server=...'.
FALLBACK = re.compile(r"(?:(?:environ\.get|getenv)\s*\([^()]*|(?:\bor|\?\?)\s*\(?\w{0,2}['\"][^'\"]*)$", re.IGNORECASE)
# What stands after one: 'Server=...' if DEV else os.environ['X'].
CHOICE = re.compile(r"[^'\"\r\n]{0,500}['\"]\s*(?:\)\s*)?if\b[^\r\n]{0,300}?\belse\b", re.IGNORECASE)
ELSE = re.compile(r"(?:\bif\b[^\r\n]*\belse\s+\w{0,2}|\belse\s*\{\s*)['\"][^'\"]*$", re.IGNORECASE)
PS_VAR = re.compile(r"^\$(?:\{(\w+)\}|(\w+))$")
# Driver code that connects, not a search that names a driver (grep SqlCommand).
CONNECTS = re.compile(r"(?:\.(?:Open|OpenAsync|to_sql|read_sql\w*)|\bconnect|\bcreate_(?:async_)?engine)\s*\(", re.IGNORECASE)
# Each place the code opens a connection. One with no connection string of its
# own (a string read from a file) still goes somewhere.
OPENS = re.compile(r"(?:\b(?P<owner>\w+)\s*\.\s*)?\b(?:connect|(?P<engine>create_(?:async_)?engine))\s*\("
                   r"(?:\s*(?P<py>\w*)(?=\s*[,)]))?"
                   r"|(?:\bNew-Object\s+(?:-TypeName\s+)?[\w.]*Connection\b(?!\w)"
                   r"|\[[\w.]*Connection\]::new\b)(?:[ \t]*(?:-ArgumentList[ \t]+)?\(?[ \t]*(?P<ps>\$\w+)(?=[ \t]*(?:[;)\r\n]|$)))?",
                   re.IGNORECASE)
ENGINE = re.compile(r"\b(\w+)\s*(?::\s*\w+\s*)?=\s*(?:\w+\s*\.\s*)?create_(?:async_)?engine\s*\(")
_DRIVER_CONNECT = r"(?:pyodbc|pymssql|mssql_python)\s*\.\s*connect\s*\("
CREATOR = re.compile(r"\bcreator\s*=\s*(?:(?P<direct>lambda\s*:\s*" + _DRIVER_CONNECT + r")|(?P<name>\w+))")
# A connection string that comes from outside the code, so no string in the code says where it goes.
OUTSIDE = re.compile(r"[\s(]*(?:os\s*\.\s*(?:environ|getenv)\b|(?:environ|getenv|open|input)\s*[\[(.]"
                     r"|sys\s*\.\s*argv\b|\$env:|\[Environment\]|Get-Content\b|Read-Host\b)", re.IGNORECASE)
# The first name in an expression such as PROD, cfg.prod, cfg['prod'] or prod_cs().
ROOT = re.compile(r"[\s(]*([A-Za-z_]\w*)[ \t]*(?:[.\[(,);\r\n]|\Z)")
KNOWN_ROOTS = {"url", "sa", "sqlalchemy", "make_url", "urllib", "quote", "quote_plus", "str", "pyodbc", "create_engine", "lambda"}
LOCAL_TARGET = re.compile(r"(?:sqlite3|duckdb)\s*\.\s*connect\s*\(|(?:(?:\w+\s*\.\s*)?create_engine\s*\(\s*)?"
                          r"\w{0,2}['\"](?:sqlite|duckdb):", re.IGNORECASE)
WITH_LOCAL = re.compile(r"\bwith\s+(closing\s*\(\s*)?((?:sqlite3|duckdb)\s*\.\s*connect\s*\([^\r\n]{0,300}?\))\s+as\s+(\w+)\s*:")
TO_SQL = re.compile(r"\.to_sql\s*\(")
OTHER_DATABASES = ("sqlite3", "aiosqlite", "duckdb", "psycopg", "psycopg2", "asyncpg", "pymysql")
# Text right before a name that makes the name a parameter or a loop variable, not a use of it.
BINDS = re.compile(r"(?:\b(?:def|function)\s+[\w:-]+\s*\([^()]*|\bparam\s*\([^()]*|\blambda\b[^:\r\n]*"
                   r"|\bfor\b(?:(?!\bin\b)[^\r\n])*)$", re.IGNORECASE)
# A .ps1 or .py file the command runs: python x.py, py -3 x.py, uv run x.py, pwsh -File x.ps1,
# & .\x.ps1, . .\x.ps1, or .\x.ps1 at the start of a command. Its code is checked
# like inline code. cat x.py or git diff x.py don't run it, so they aren't read.
_SCRIPT = r"""(?P<path>"[^"\r\n]+\.(?:ps1|py)"|'[^'\r\n]+\.(?:ps1|py)'|[^\s;|&()'"]+\.(?:ps1|py))(?=$|[\s;|&)'"])"""
_UV_OPTIONS = r"""(?:-[\w.-]+(?:=\S+)?(?:\s+(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\s'"-]\S*))?\s+)*"""
RUNS_SCRIPT = re.compile(
    r"(?:\b(?:python[\d.]*|py)(?:\.exe)?\s+(?:-[WX]\s+\S+\s+|-[\w.-]+\s+){0,20}"
    r"|\buv(?:\.exe)?\s+" + _UV_OPTIONS + r"run\s+" + _UV_OPTIONS +
    r"|(?<![\w-])-File\s+"
    r"|(?:^|[;|{(]|&&|\|\|)[ \t]*(?:(?:[A-Za-z_]\w*=(?:'[^'\n]*'|\"[^\"\n]*\"|[^\s;|&(){}'\"])*|time|env|exec|nohup)\s+)*(?:[&.]\s+)?"
    r"|(?<![\w&])&\s*)" + _SCRIPT, re.IGNORECASE | re.MULTILINE)
# The folders a script path can be relative to: cd sub, Set-Location sub, uv run --directory sub.
CHANGES_DIR = re.compile(
    r"""(?:(?:^|[;|&({"'])[ \t]*(?:cd|chdir|pushd|sl|Set-Location|Push-Location)\s+(?:(?:-\w+|--|/d)\s+)*"""
    r"""|--(?:directory|project)[=\s]\s*)("[^"\r\n]+"|'[^'\r\n]+'|[^\s;|&()'"]+)""", re.IGNORECASE | re.MULTILINE)
MCP_SQL_FIELDS = ("query", "sql", "statement", "batch", "query_text")
MCP_SERVER_FIELDS = ("server", "server_name", "serverName", "instance")

SERVER_FLAGS = {"sqlcmd": ("-S", "--server"),
                "ps": ("-serverinstance", "-sqlinstance", "-sqlserver", "-server", "-instance")}
FILE_FLAGS = {"sqlcmd": ("-i", "--input-file"),
              "ps": ("-inputfile", "-file")}
CD = ("cd", "chdir", "pushd", "set-location", "sl", "push-location")
WRITES_FILE = ("tee", "tee-object", "set-content", "add-content", "out-file")
PRINTS = ("echo", "printf", "write-output")
SHELLS = {"bash": "bash", "sh": "bash", "wsl": "bash", "cmd": "bash",
          "powershell": "ps", "pwsh": "ps"}

# SQL that reaches sqlcmd from a file without -i: "$(cat q.sql)", (Get-Content q.sql), cat q.sql | sqlcmd.
READERS = ("cat", "type", "gc", "get-content")
FILTERS = READERS + ("head", "tail", "sed", "awk", "grep", "tr", "iconv", "envsubst")
_ARGS = r"""(?P<{}>(?:'[^'\n]{{0,500}}'|"[^"\n]{{0,500}}"|[^()`|;&'"])*)"""
# Only Get-Content can follow a bare parenthesis: (type = 'U') is a column.
SEARCHES = FILTERS + ("rg", "egrep", "fgrep", "ag", "ack", "findstr", "select-string", "sls")
SUBSTITUTED = re.compile(r"(?:\$\(|`)[ \t]*(?:(?P<reader>" + "|".join(FILTERS) + r")\s|<(?!<))" + _ARGS.format("args")
                         + r"|\([ \t]*(?:gc|get-content)\s" + _ARGS.format("ps_args")
                         + r"|ReadAllText\s*\(\s*(?P<path>'[^']+'|\"[^\"]+\"|\$\w+)", re.IGNORECASE)
JOIN_PATH = re.compile(r"\(\s*Join-Path\s+(?:-Path\s+)?['\"]?([^\s'\"()]+)['\"]?\s+(?:-ChildPath\s+)?['\"]?([^\s'\"()]+)['\"]?\s*\)",
                       re.IGNORECASE)
ASSIGNS = re.compile(r"^(?:(?:export|local|declare)\s+)?(?:\[[\w.]+\]\s*)?\$?(\w+)\s*=\s*(?=\S)(.*)", re.DOTALL)
NOT_SQL_FLAG = re.compile(r"(?:(?<![\w-])-(?:[PUSdoHlt]|(?i:-?(?:password|username|user-name|server|serverinstance|sqlinstance"
                          r"|database|database-name|credential))))[\s=:]*[\"']?$")
QUERY_FLAG = r"(?<![\w-])-(?:[Qq]|(?i:-?(?:initial-)?query))[\s=:]*[\"']?"
KEYWORDS = ("do", "then", "else", "!", "if", "elif", "while", "until", "time")
# What can stand before a script that it runs: perflock ./run.sh, timeout 60 bash run.sh.
LAUNCHERS = KEYWORDS + ("bash", "sh", "zsh", "dash", "ksh", "source", ".", "env", "nohup", "exec", "timeout",
                        "nice", "sudo", "command", "perflock", "stdbuf", "caffeinate", "wsl", "xargs")


RUNS_INSIDE = re.compile(r"\$\(|`|[<>]\(")
CAN_RUN_NOTES = re.compile(r"\b(?:ba|z|da|k)?sh\b|\b(?:ssh|source|eval|exec|xargs|docker|podman|kubectl|wsl|pwsh|powershell|cmd)\b"
                           r"|(?:^|[\s;&|(])\.\s|\.(?:sql|bash|py|ps1|bat|cmd)\b", re.IGNORECASE)

# Python from a heredoc that edits a .md or .txt file: it imports only these, and starts nothing.
PY_IMPORT = re.compile(r"^[ \t]*(?:import|from)\b[^\n]*|;[ \t]*(?:import|from)\b[^\n]*", re.MULTILINE)
PY_SAFE_IMPORT = re.compile(r"[;\s]*(?:import\s+(?:(?:sys|os|re|json|io|csv|glob|string|textwrap|datetime|pathlib)[\s,]*)+"
                            r"|from\s+(?:re|json|io|csv|glob|string|textwrap|datetime|pathlib)\s+import\s+[\w\s,]+)")
PY_STARTS = re.compile(r"\b(?:subprocess|importlib|__\w+__|builtins|globals|locals|vars|getattr|exec|eval|compile|modules)\b"
                       r"|\bos\s*\.\s*(?:system|popen|exec|spawn|posix_spawn|startfile)|\bos\b(?!\s*\.)(?!\s*(?:,|$))"
                       r"|\.(?:sql|sh|bash|py|ps1|bat|cmd|zsh)\b", re.IGNORECASE | re.MULTILINE)


def deny(reason):
    msg = (f"Blocked by block_sql_writes.py: {reason}. "
           "Don't try this a different way. Stop, and tell the human what you "
           "were trying to do and why.")
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": msg}}))
    sys.exit(0)


def host(server):
    # tcp:DEV-SQL01,1433 and DEV-SQL01\INST both count as DEV-SQL01
    s = re.sub(r"^(?i:tcp|np|lpc):", "", server.strip())
    return re.split(r"[,\\]", s)[0].upper()


PROJECT_FILE = os.path.join(".claude", "sqlserver-write-guard.json")
COPY_SERVERS = []
COPY_SCRIPTS = []
COPY_NOTE = ""
COPY = "(the server of a copy script)"  # compared with "is", so a command can't write it


def bare_host_names(names, source):
    # Each configured name must be a bare host name. The hook compares host
    # names only, so a name with an instance or a port would make every
    # instance and port on that host the copy. One bad entry makes the whole
    # list invalid, the same as a project file that can't be read.
    # Returns (names, note).
    for n in names:
        if not (isinstance(n, str) and n.strip() and host(n) == n.strip().upper()):
            return [], (f" ({source} has {n!r}, which is not a bare host name. The hook compares host "
                        "names only, so every instance and port on a named host counts as the copy. "
                        "Name the host alone, such as DEV-SQL01)")
    return [n.strip() for n in names], ""


def script_paths(names, source, base):
    # The full path of each script in copy_scripts. base is the folder that a relative path starts from,
    # or None when it has to be a full path. One bad entry makes the whole list invalid.
    paths = []
    for n in names:
        if not (isinstance(n, str) and n.strip()) or (
                base is None and not re.match(r"[~/]|[A-Za-z]:[\\/]", n.strip())):
            return [], f" ({source} has {n!r}, which is not the full path of a script)"
        paths.append(os.path.normcase(os.path.realpath(resolve(n.strip(), base or os.getcwd()))))
    return paths, ""


def load_copy_scripts():
    # Which scripts only connect to the copy: copy_scripts, from the same place as copy_servers.
    project = os.path.abspath(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd())
    path = os.path.join(project, PROJECT_FILE)
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8-sig") as f:
                names = json.load(f).get("copy_scripts", [])
            if not isinstance(names, list):
                raise ValueError("copy_scripts is not a list")
        except Exception as e:
            return [], f" ({PROJECT_FILE} couldn't be read: {type(e).__name__}: {e})"
        return script_paths(names, PROJECT_FILE, project)
    raw = os.environ.get("CLAUDE_PLUGIN_OPTION_COPY_SCRIPTS") or ""
    return script_paths([n for n in raw.split(",") if n.strip()], "the copy_scripts plugin setting", None)


def load_copy_servers():
    # Which servers are the copy. The project file wins when it exists, even
    # when its list is empty. Otherwise the plugin's copy_servers setting, which
    # Claude Code passes in CLAUDE_PLUGIN_OPTION_COPY_SERVERS as one string of
    # names separated by commas. Empty means no server counts as the copy, so
    # every write is blocked. A project file that can't be read, or that holds a
    # name that is not a bare host name, counts as an empty list, not as a
    # missing file.
    # Returns (names, note). The note explains why a list was refused.
    path = os.path.join(os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd(), PROJECT_FILE)
    if os.path.isfile(path):
        try:
            with open(path, encoding="utf-8-sig") as f:
                names = json.load(f)["copy_servers"]
            if not isinstance(names, list):
                raise ValueError("copy_servers is not a list")
        except Exception as e:
            return [], f" ({PROJECT_FILE} couldn't be read: {type(e).__name__}: {e})"
        return bare_host_names(names, PROJECT_FILE)
    raw = os.environ.get("CLAUDE_PLUGIN_OPTION_COPY_SERVERS") or ""
    pieces = [n for n in raw.split(",") if n.strip()]
    # The setting is split on commas, so DEV-SQL01,1433 would become the names
    # DEV-SQL01 and 1433 and pass the bare host check as two copies. Windows
    # allows no computer name made only of digits, so a piece of only digits is
    # a port and the whole list is refused.
    for n in pieces:
        if n.strip().isdigit():
            return [], (f" (the copy_servers plugin setting has {n.strip()!r}, which looks like a port. "
                        "A port isn't allowed, and names are separated by commas, so DEV-SQL01,1433 reads "
                        "as the two names DEV-SQL01 and 1433. Name the host alone, such as DEV-SQL01)")
    return bare_host_names(pieces, "the copy_servers plugin setting")


def split_commands(cmd, shell):
    # Split on | || && ; & and newlines that aren't inside quotes.
    # Returns (separator before it, text) pairs.
    esc = "`" if shell == "ps" else "\\"
    parts, buf, sep, quote, i = [], [], "", None, 0
    while i < len(cmd):
        c = cmd[i]
        if quote:
            buf.append(c)
            if c == esc and quote == '"' and i + 1 < len(cmd):
                buf.append(cmd[i + 1])
                i += 1
            elif c == quote:
                quote = None
        elif c == esc and i + 1 < len(cmd):
            buf += [c, cmd[i + 1]]
            i += 1
        elif c in "\"'":
            quote = c
            buf.append(c)
        elif cmd[i:i + 2] in ("&&", "||"):
            parts.append((sep, "".join(buf)))
            buf, sep = [], cmd[i:i + 2]
            i += 1
        elif c in "|;\n" or (c == "&" and cmd[i - 1:i] not in ("<", ">")
                             and cmd[i + 1:i + 2] != ">" and "".join(buf).strip()):
            parts.append((sep, "".join(buf)))
            buf, sep = [], c
            if c == "|" and cmd[i + 1:i + 2] == "&":
                i += 1
        else:
            buf.append(c)
        i += 1
    parts.append((sep, "".join(buf)))
    out, pipe = [], False
    for s, t in parts:
        # A line can end with the pipe: the next line is still its other side.
        s = "|" if pipe and s == "\n" else s
        pipe = s == "|" and not t.strip()
        if t.strip():
            out.append((s, t.strip()))
    return out


def split_words(text, shell):
    esc = "`" if shell == "ps" else "\\"
    words, buf, quote, i = [], [], None, 0
    while i < len(text):
        c = text[i]
        if quote:
            buf.append(c)
            if c == esc and quote == '"' and i + 1 < len(text):
                buf.append(text[i + 1])
                i += 1
            elif c == quote:
                quote = None
        elif c == esc and i + 1 < len(text):
            buf += [c, text[i + 1]]
            i += 1
        elif c in "\"'":
            quote = c
            buf.append(c)
        elif c.isspace():
            if buf:
                words.append("".join(buf))
                buf = []
        else:
            buf.append(c)
        i += 1
    if buf:
        words.append("".join(buf))
    return words


def dequote(word, shell):
    # What the program gets after the shell takes the quotes off.
    # Backslashes in C:\paths stay, since Claude writes those unquoted.
    esc = "`" if shell == "ps" else "\\"
    out, quote, i = [], None, 0
    while i < len(word):
        c = word[i]
        nxt = word[i + 1] if i + 1 < len(word) else ""
        if quote:
            if c == quote:
                quote = None
            elif c == esc and quote == '"' and nxt and (shell == "ps" or nxt in '"\\$`'):
                out.append(nxt)
                i += 1
            else:
                out.append(c)
        elif c in "\"'":
            quote = c
        elif c == esc and nxt and (shell == "ps" or nxt in " \t\"';|&<>()$`\\"):
            out.append(nxt)
            i += 1
        else:
            out.append(c)
        i += 1
    return "".join(out)


def program(word, shell):
    w = dequote(word, shell).lstrip("$({&").rstrip(")}")
    return re.split(r"[\\/]", w)[-1].lower()


@functools.lru_cache(maxsize=None)  # cygpath is slow
def resolve(path, base):
    p = re.sub(r"\$env:(\w+)", lambda m: os.environ.get(m.group(1), m.group(0)), path, flags=re.IGNORECASE)
    p = os.path.expanduser(os.path.expandvars(p))
    if os.name == "nt" and p.startswith("/"):
        # Git Bash paths: /c/work/q.sql is C:/work/q.sql, and /tmp is %TEMP%.
        drive = re.match(r"^/([a-zA-Z])(?=/|$)(.*)", p)
        if drive:
            p = drive.group(1).upper() + ":" + (drive.group(2) or "/")
        elif p == "/tmp" or p.startswith("/tmp/"):
            p = tempfile.gettempdir() + p[4:]
        elif shutil.which("cygpath"):
            try:
                p = subprocess.run(["cygpath", "-w", p], capture_output=True, text=True,
                                   timeout=3).stdout.strip() or p
            except (OSError, subprocess.SubprocessError):
                pass
    if not os.path.isabs(p):
        p = os.path.join(base, p)
    return os.path.normcase(os.path.abspath(p))


def expands(text, shell):
    # True if the shell would put something into this text that isn't in the
    # command: $variables, $(commands), `commands`, or (PowerShell expressions).
    if "$" in text or (shell == "bash" and "`" in text) or "_EXPANDS__" in text:
        return True
    quote = None
    for c in text:
        if quote:
            quote = None if c == quote else quote
        elif c in "\"'":
            quote = c
        elif c == "(":
            return True
    return False


def take_value(words, j, flag, kind):
    # -S DEV, -SDEV, --server=DEV, -ServerInstance:DEV. Returns (value, next j).
    w = words[j]
    named = kind == "ps" or flag.startswith("--")
    low = w.lower() if named else w
    if low == flag:
        if j + 1 >= len(words):
            return None, j + 1
        value, j = words[j + 1], j + 2
        while value.endswith(",") and j < len(words):
            value, j = value + words[j], j + 1
        return value, j
    for joiner in ("=", ":") if named else ("",):
        if low.startswith(flag + joiner) and len(w) > len(flag + joiner):
            return w[len(flag + joiner):], j + 1
    return None, j


def file_args(words, shell):
    # The words of cat, sed and friends that can be files.
    names, skip = [], False
    for w in words:
        if skip or w.startswith("<<"):
            skip = w == "<<<"
            continue
        if w.count(")") > w.count("("):
            w = w.rstrip(")")
        name = dequote(re.sub(r"^<", "", w), shell)
        if name and not re.match(r"-|\d*>", name):
            names.append(name)
    return names


def substituted(text, shell):
    # (a little text before it, files, True if they are read whole) for each $(cat q.sql) in this text.
    for m in SUBSTITUTED.finditer(text):
        if m.group("path"):
            names = [m.group("path").strip("\"'")]
        else:
            names = file_args(split_words(m.group("args") or m.group("ps_args") or "", shell), shell)
        if names:
            yield text[max(0, m.start() - 60):m.start()], names, (m.group("reader") or "cat").lower() in READERS


def expand_names(names, values, base):
    # Fill in $f and *.sql when the command itself says what they are.
    out = []
    for name in names:
        options = [name]
        for m in re.finditer(r"\$\{?(\w+)\}?", name):
            known = values.get(m.group(1).lower())
            if known:
                options = [o.replace(m.group(0), v) for o in options for v in known][:200]
        for option in options:
            found = sorted(glob.glob(resolve(option, base)))[:200] if re.search(r"[*?\[]", option) else []
            out += found or [option]
    return out


def shell_script(words, shell, base):
    # (its path, its text, where its arguments start) when these words run a shell script.
    beside = None  # tools/perflock run.sh can mean the run.sh that is next to perflock
    for j, w in enumerate(words):
        name = dequote(w, shell)
        if re.sub(r"\.exe$", "", program(w, shell)) in LAUNCHERS or re.match(r"-|\w+=|[\d.]+[smhd]?$", name):
            if re.match(r"[^-=]*[\\/]", name):
                beside = os.path.dirname(resolve(name, base))
            continue
        path = resolve(name, base)
        if not os.path.isfile(path) and not re.search(r"[\\/]", name):
            near = os.path.join(beside, name) if beside else ""
            path = near if os.path.isfile(near) else shutil.which(name) or path
        try:
            if not os.path.isfile(path):
                return None
            with open(path, "rb") as f:
                raw = f.read(1024 * 1024)
        except (OSError, ValueError):
            return None
        if not (re.search(r"\.(?:sh|bash)$", path, re.IGNORECASE) or re.match(rb"#![^\n]*sh\b", raw)):
            return None
        code = re.sub(r"(?m)^[ \t]*#.*$", "", raw.decode("utf-8", errors="replace").replace("\r\n", "\n"))
        return path, code, j + 1
    return None


def copy_script_calls(calls, code, command):
    # The calls of a script that a person listed in copy_scripts: a server that the script gets from its
    # own settings is the copy. One that is written out, or that the command can choose, is still checked.
    def chosen(server):
        for name in re.findall(r"\$\{?(\w+)", server):
            if name.isdigit() or re.search(r"\b" + name + r"=", command) or re.search(
                    r"\b" + name + r"=[^\n;]*\$\{?(?:[\d@*]|OPTARG)", code):
                return True
        return False

    if re.search(r"\bSQLCMDSERVER=", command):
        return calls or [[]]
    return [[COPY if "$" in s and not chosen(s) else s for s in servers] or [COPY] for servers in calls or [[]]]


def script_inputs(code, given):
    # The .sql files, and the text, that a script can send from what it was given.
    names, texts, output = [], [], False
    calls = "\n".join(line for line in re.sub(r"\\\n", " ", code).split("\n") if SENDS_SQL.search(line))
    # Can any sqlcmd line in the script take input at all?
    if not re.search(r"\$\{?[@*1-9]|(?<!\S)-i|<|(?<!\|)\|(?!\|)[^|]*sqlcmd|-[Qq]\s*[\"']?\$", calls):
        return names, texts
    sends_all = "shift" in code or re.search(r"\$\{?[@*]", calls)
    copies = {}
    for name, number in re.findall(r"(?m)^[ \t]*(?:local[ \t]+)?(\w+)=[\"']?\$\{?(\d+)\b", code):
        copies.setdefault(int(number), []).append(name)
    for number, w in enumerate(given, 1):
        if output or w in ("-o", "--out", "--output", "--output-file"):
            output = not output
            continue
        if re.match(r"-o\S|--out[\w-]*=", w):
            continue
        uses = re.findall(r"(-o\s*|>\s*)?[\"']?\$\{?" + str(number) + r"\b", code)
        if uses and all(uses):
            continue  # the script writes this file
        names += [n for n in re.split(r"[=,]", re.sub(r"^(?:<|-i)", "", w)) if n.lower().endswith(".sql")]
        # Text counts as SQL only when this argument, or a variable set from it, reaches sqlcmd as SQL.
        arg = r"\$\{?(?:" + "|".join([str(number)] + copies.get(number, [])) + r")(?!\w)"
        sends_text = sends_all or re.search(QUERY_FLAG + r"[^\"\n]*" + arg, calls) or re.search(
            r"(?:echo|printf)\b[^|\n]*" + arg + r"[^|\n]*\|[^|\n]*sqlcmd|<<<\s*[\"']?" + arg, calls)
        if sends_text and re.search(r"\s", w):
            texts.append(w)
    return names, texts


def analyze(command, shell, base, found, depth=0):
    # Fills found["calls"] (one server list per sqlcmd/Invoke-Sqlcmd/dbatools
    # call), found["files"] (paths it reads), found["written"] (paths the
    # command writes from its own text), and found["bases"]. found["sources"]
    # has the other files whose text is sent: (paths, folders, block if one
    # can't be read). found["handed"] has the text given to a script that runs sqlcmd.
    def heredoc(m):
        delim, dash = m.group(3), m.group(1)
        body = []
        while rest:
            line = rest.pop(0)
            if (line.lstrip("\t") if dash else line).rstrip("\r") == delim:
                break
            body.append(line)
        body = "\n".join(body)
        bodies.append(body)
        literal = m.group(2) or not expands(body, "bash")
        return "<<__HEREDOC_OK__" if literal else "<<__HEREDOC_EXPANDS__"

    def note_written(word, appends):
        name = dequote(word, shell)
        for path in {resolve(n, base) for n in [name] + expand_names([name], values, base)}:
            # Adding to a file keeps what is in it, so that file still gets read.
            if not (appends and os.path.isfile(path)):
                found["written"].add(path)

    def splatted(part):
        # The text of the hashtable behind each @p, or None when it isn't in the command.
        out = []
        for name in re.findall(r"(?<!\S)@(\w+)", part):
            table = re.findall(r"(?i)\$" + name + r"\s*=\s*@\{[^}]*\}|\$" + name + r"[.\[][^\n;]*", text)
            if not table:
                return None
            out += table
        return "\n".join(out)

    bodies, lines, rest = [], [], command.split("\n")
    while rest:
        line = rest.pop(0)
        lines.append(HEREDOC.sub(heredoc, line))
    text = "\n".join(lines)
    text = HERESTRING.sub(lambda m: "'__HERESTRING_OK__'" if m.group(1) == "'" or "$" not in m.group(2)
                          else "'__HERESTRING_EXPANDS__'", text)

    if shell == "ps":
        text = JOIN_PATH.sub(lambda m: "'" + re.sub(r"(?i)^\$(?:PWD|PSScriptRoot)$", ".", m.group(1)) + "/" + m.group(2) + "'", text)

    prev_prints, prev_part, origin = False, "", base
    # piped: the files in what this part gets from a pipe. variables: the files
    # in each variable. values: the variables that are plain text.
    # groups: (where it ends, folder before it, its files) for ( ), { } and loops.
    piped, variables, values, groups = [], {}, {}, []
    for sep, part in split_commands(text, shell):
        words = split_words(part.lstrip("({ "), shell)
        if not words:
            continue
        first = program(words[0], shell)

        if first in CD:
            args = [w for w in words[1:] if not w.startswith("-")]
            if args:
                base = resolve(expand_names([dequote(args[0], shell)], values, base)[0], base)
            prev_prints, piped = False, []
            if groups and groups[-1][0] == ")" and part.count(")") > part.count("("):
                base = groups.pop()[1]
            continue

        came_in = piped if sep == "|" else []
        came_text = prev_part if sep == "|" else ""
        prev_part = part
        loop = (re.match(r"(?:(?:do|then|else)\s+)?for\s+(\w+)\s+in\s+(.*)", part, re.DOTALL)
                or re.match(r"(?i)foreach\s*\(\s*\$(\w+)\s+in\s+([^()]*)\)", part))
        if loop:
            items = loop.group(2).replace(",", " ") if shell == "ps" else loop.group(2)
            values.setdefault(loop.group(1).lower(), []).extend(expand_names(
                [dequote(w, shell) for w in split_words(items, shell)], values, base))
        # Every file whose text this part sends on: cat q.sql, "$(cat q.sql)" and "$q".
        reads = []
        run = [w for w in words if w not in KEYWORDS]
        if run and program(run[0], shell) in FILTERS:
            reads.append((file_args(run[1:], shell), [base, origin], program(run[0], shell) in READERS))
        inner_text = "\n".join([part] + (bodies if "__HEREDOC_EXPANDS__" in part else []))
        m = ASSIGNS.match(part)
        if m:
            rhs, name = m.group(2), m.group(1).lower()
            if re.match(r"(?:gc|get-content|cat|type)\s", rhs, re.IGNORECASE):
                rhs = "$(" + rhs + ")"
            files = [(expand_names(names, values, base), [base, origin], whole) for _, names, whole in substituted(rhs, shell)]
            if files:
                variables.setdefault(name, []).extend(files)
            elif len(split_words(rhs, shell)) == 1 and not re.search(r"[`(]", rhs):
                values.setdefault(name, []).extend(expand_names([dequote(rhs, shell)], values, base))
        else:
            for before, names, whole in substituted(inner_text, shell):
                if not NOT_SQL_FLAG.search(before):
                    reads.append((names, [base, origin], whole and not re.search(r"\w=[\"']?$", before)))
            splat = splatted(part) if shell == "ps" else ""
            for name, files in variables.items():
                used = r"(?i:[$@]\{?" + name + r"\b)"
                # Query = (gc q.sql) in the hashtable is a variable named query here.
                if splat is None or re.search(used, inner_text) or (
                        splat and re.search(used + r"|(?i:(?<![\w$])" + name + r"\s*=)", splat)):
                    sent = re.search(QUERY_FLAG + used, part) or first in PRINTS
                    reads += [(names, where, bool(whole and sent)) for names, where, whole in files]
        reads = [(expand_names(names, values, base), where, whole) for names, where, whole in reads]
        piped = came_in + reads
        for group in groups:
            group[2].extend(reads)
        if re.match(r"\(|\{\s|(?:for|while|until|if)\s", part):
            end = ")" if part[0] == "(" else "}" if part[0] == "{" else "fi" if part.startswith("if") else "done"
            groups.append((end, base, came_in + reads))
        if groups and (words[0] == groups[-1][0] or (groups[-1][0] == ")" and part.count(")") > part.count("("))):
            end, before_group, files = groups.pop()
            base, piped = before_group if end == ")" else base, files

        # Does this part write a file, from text that's right here in the command?
        targets, skip = [], set()
        appends = (any(re.match(r"[0-9&]?>>", w) for w in words) or first in ("add-content", "ac")
                   or (first in ("tee", "tee-object") and any(w.lower() in ("-a", "--append", "-append") for w in words)))
        for j, w in enumerate(words):
            m = re.match(r"^[0-9&]?>>?(.*)$", w)
            if m and not m.group(1).startswith("&"):
                skip.add(j)
                if m.group(1):
                    targets.append(m.group(1))
                elif j + 1 < len(words):
                    targets.append(words[j + 1])
                    skip.add(j + 1)
        content = [w for j, w in enumerate(words) if j not in skip]
        literal = any("__HEREDOC_OK__" in w or "__HERESTRING_OK__" in w for w in content)
        prints = ((literal or first in PRINTS or words[0][0] in "\"'")
                  and not expands(" ".join(content), shell)
                  # cat other.sql <<'EOF' > q.sql copies other.sql, not the heredoc
                  and not (first == "cat" and any(not w.startswith(("-", "<<")) for w in content[1:])))
        if first in WRITES_FILE:
            fed = prev_prints and sep == "|"
            for k, w in enumerate(words[1:-1], 1):
                if w.lower() in ("-value", "-inputobject") and words[k + 1][0] in "\"'" \
                        and "$" not in words[k + 1]:
                    fed = True
            if fed or prints:
                for w in words[1:]:
                    if not w.startswith("-"):
                        note_written(w, appends)
            prints = fed or prints
        if prints:
            for target in targets:
                note_written(target, appends)
        prev_prints = prints

        tool = next((j for j, w in enumerate(words)
                     if SQLCMD_TOOL.match(program(w, shell)) or PS_TOOL.match(program(w, shell))), None)
        inner_shell = SHELLS.get(re.sub(r"\.exe$", "", first), shell)
        for w in words[:tool]:
            inner = dequote(w, shell)
            if (depth < 3 and w[0] in "\"'" and re.search(r"\s", inner)
                    and (SENDS_SQL.search(inner) or (first in SHELLS and re.search(r"\.(?:sh|bash)\b", inner)))):
                analyze(inner, inner_shell, base, found, depth + 1)
                if first in SHELLS or first in ("docker", "kubectl", "podman", "ssh", "sudo"):
                    found["sources"] += [(names, where, False) for names, where, _ in came_in]
        if inner_shell != shell or first in SHELLS:
            for body in bodies:
                if depth < 3 and SENDS_SQL.search(body):
                    analyze(body, inner_shell, base, found, depth + 1)
        if tool is None:
            # out=$(./run.sh q.sql) runs it too.
            call = re.sub(r"^(?:\w+=)?[\"']?\$\(\s*", "", part.lstrip("({ "))
            call = split_words(call if call.count(")") <= call.count("(") else call.rstrip("\"' ").rstrip(")"), shell)
            script = shell_script(call, shell, base) if depth < 3 and not found.get("in_script") else None
            if script and SENDS_SQL.search(script[1]):
                path, code, start = script
                given = []
                for j, w in enumerate(call[start:], start):
                    if not re.match(r"[0-9&]?>|<<", w) and not re.match(r"[0-9&]?>>?$", call[j - 1]):
                        given.append(dequote(w, shell))
                names, texts = script_inputs(code, given)
                texts += [t for t in [came_text] + (bodies if "<<" in part else []) if t]
                if names or texts or piped:
                    inner = {"calls": [], "files": [], "written": set(), "bases": [], "sources": [], "handed": [],
                             "in_script": True}
                    analyze(code, "bash", base, inner, depth + 1)
                    # sqlcmd "$@" in the script gets the -S that the script was given.
                    named = [dequote(v, shell) for j in range(start, len(call))
                             for flag in SERVER_FLAGS["sqlcmd"] for v in take_value(call, j, flag, "sqlcmd")[:1] if v]
                    calls = inner["calls"]
                    if os.path.normcase(os.path.realpath(path)) in COPY_SCRIPTS:
                        calls = copy_script_calls(calls, code, command)
                    found["calls"] += [c + named for c in calls] or [[]]
                    found["handed"].append("\n".join(texts))
                    found["sources"] += [(expand_names(names, values, base), [base, os.path.dirname(path)], False)] + piped
            continue

        after = words[tool + 1:]
        reads_stdin = not any(re.match(r"-[Qqi]|--(?:query|input-file|initial-query)|(?i:-query|-inputfile)", w)
                              and not (w == "-i" and after[k + 1:k + 2] in (["/dev/stdin"], ["-"]))
                              for k, w in enumerate(after))
        # In grep sqlcmd q.sql and cat q.sql | rg sqlcmd, sqlcmd is only a word.
        found["sources"] += reads[1:] if run and program(run[0], shell) in FILTERS else reads
        if not (run and program(run[0], shell) in SEARCHES) and (reads_stdin or re.search(QUERY_FLAG + r"\$_", part)):
            strict = SQLCMD_TOOL.match(program(words[tool], shell)) or not reads_stdin
            found["sources"] += [(names, where, bool(whole and strict)) for names, where, whole in came_in]

        kind = "sqlcmd" if SQLCMD_TOOL.match(program(words[tool], shell)) else "ps"
        servers, j = [], tool + 1
        while j < len(words):
            w = words[j]
            for flag in SERVER_FLAGS[kind]:
                value, nj = take_value(words, j, flag, kind)
                if value is not None:
                    value = dequote(value, shell)
                    if kind == "ps":
                        servers += [s for s in value.split(",") if s.strip() and not s.strip().isdigit()]
                    else:
                        servers.append(value)
                    j = nj
                    break
            else:
                for flag in FILE_FLAGS[kind]:
                    value, nj = take_value(words, j, flag, kind)
                    if value is not None:
                        for path in dequote(value, shell).split(","):
                            if path.strip():
                                found["files"].append((path.strip(), [base]))
                        j = nj
                        break
                else:
                    m = re.match(r"^<(?!<)(.*)$", w) if kind == "sqlcmd" else None
                    if m:
                        target = m.group(1) or (words[j + 1] if j + 1 < len(words) else "")
                        if target:
                            found["files"].append((dequote(target, shell), [base]))
                    j += 1
        found["calls"].append(servers)
        found["bases"].append(base)


LITERAL = re.compile(r"'([^']*)'|\"([^\"$`]*)\"")


def ps_var_values(text, name):
    # Every value the code gives the PowerShell variable $name, when each one is
    # a literal: $s = 'X', or foreach ($s in 'X', 'Y'). None when any value
    # isn't a literal, or the variable is a parameter, or nothing assigns it.
    n = re.escape(name)
    ref = rf"\$(?:\{{{n}\}}|{n}\b)"
    if re.search(rf"{ref}\s*[-+*/%?]=", text, re.IGNORECASE) or \
            re.search(rf"(?:\bparam\s*\(|\bfunction\s+[\w-]+\s*\()[^)]*{ref}", text, re.IGNORECASE):
        return None
    values = []
    for m in re.finditer(rf"{ref}\s*=(?!=)\s*([^\r\n;]*)", text, re.IGNORECASE):
        lit = LITERAL.fullmatch(m.group(1).strip())
        if not lit:
            return None
        values.append(lit.group(1) if lit.group(1) is not None else lit.group(2))
    for m in re.finditer(rf"\bforeach\s*\(\s*{ref}\s+in\s+([^)]*)\)", text, re.IGNORECASE):
        items = re.sub(r"^\s*@\(", "", m.group(1)).split(",")
        for item in items:
            lit = LITERAL.fullmatch(item.strip())
            if not lit:
                return None
            values.append(lit.group(1) if lit.group(1) is not None else lit.group(2))
    return [v for v in values if v.strip()] or None


def set_once(text, name):
    return times_set(text, name) == 1


def times_set(text, name, parameters=False):
    # How many plain assignments set the variable, when the code otherwise only
    # passes it on: an argument, or name.something. Any other use may give it
    # another value, and then this is -1. With parameters=True, a function
    # parameter of the same name is taken to be the same thing.
    n = re.escape(name.lstrip("$"))
    ref = rf"[$:]{n}\b" if name.startswith("$") else rf"(?<![\w.$]){n}\b"
    sets = 0
    for m in re.finditer(ref, text, re.IGNORECASE):
        before, after = text[max(0, m.start() - 300):m.start()], text[m.end():m.end() + 80]
        if re.search(r"(?:^|\n)[^\n'\"]*#[^\n'\"]*\Z" if m.start() <= 300 else r"\n[^\n'\"]*#[^\n'\"]*\Z", before) \
                or (before.endswith("{") and re.match(r"[}!:](?!=)", after)):
            continue  # in a comment, or {name} in an f-string
        if re.search(r"(?:^|[;\r\n{'\"])\s*(?:\[[\w.]+\]\s*)?$", before) and \
                re.match(r"\s*(?::\s*[\w.]+\s*)?=(?!=)", after):
            sets += 1
        elif parameters and re.search(r"\bdef\s+\w+\s*\([^()]*\Z", before):
            continue
        elif BINDS.search(before) or m.group(0).startswith(":") or not (
                re.match(r"\s*\.\s*\w", after)
                or re.search(r"(?:[(,=]|Connection|-ArgumentList)\s*$", before, re.IGNORECASE)
                and re.match(r"[ \t]*(?:[,);\r\n]|$)", after)
                or re.search(r"\b(?:assert|if|not|return)[ \t]+\Z", before)
                and re.match(r"[ \t]*(?:[:,);\r\n]|$)", after)):
            return -1
    return sets


def call_args(text, start):
    # The arguments of a call, from just after its "(". None when they are too long or odd to read.
    m = ARGS.match(text, start, start + 3000)
    return m.group(0) if m else None


def is_outside(text, at, known):
    # True when the expression here is read from outside the code: the
    # environment, a file, or a name the code uses but never sets.
    if OUTSIDE.match(text, at):
        return True
    root = ROOT.match(text, at)
    if not root or root.group(1).lower() in KNOWN_ROOTS:
        return False
    line = re.compile(r"[^\r\n]{0,500}").match(text, at).group(0)
    if CONN_SERVER.search(line) or URL_SERVER.search(line):
        return False
    name = root.group(1)
    if name not in known:
        n = re.escape(name)
        known[name] = bool(re.search(
            rf"(?<![\w.]){n}\s*(?::\s*[\w.]+\s*)?=(?!=)|\b(?:def|class|as)\s+{n}\b"
            rf"|\b(?:for|def|lambda)\b[^\r\n]{{0,300}}\b{n}\b", text))
    return not known[name]


def never_used(text, at, counts):
    # True for a string whose variable the code sets and never mentions again,
    # and for one in a comment.
    line = text[max(text.rfind("\n", 0, at) + 1, at - 300):at]
    if re.match(r"\s*#", line):
        return True
    m = re.match(r"\s*(?:\$|(?=\w))(\w+)\s*(?::\s*\w+\s*)?=(?!=)", line)
    if not m or CONNECTS.search(line + "("):
        return False
    name = m.group(1).lower()
    if not counts:
        counts.update(collections.Counter(w.lower() for w in re.findall(r"(?<![\w-])\w+(?![\w-])", text)))
    return counts[name] == 1


def from_outside(text, name, known):
    # True when a line sets the variable from the environment, a file, an argument or an import.
    n = re.escape(name)
    if re.search(rf"\bimport\b(?:[^\r\n'\";]{{0,300}}|\s*\([^()]{{0,1000}})(?<![\w.]){n}\b", text):
        return True
    return any(is_outside(text, m.end(), known) for m in re.finditer(
        rf"(?<![\w.]){n}\s*(?::\s*[\w.]+\s*)?=(?!=)", text, re.IGNORECASE))


def without_local_to_sql(text):
    # The same code, less each to_sql() that writes to a SQLite or DuckDB file.
    plain = WITH_LOCAL.sub(r"\3 = \2 ", text)
    local = {}

    def swap(m):
        args = call_args(text, m.end()) or ""
        target = re.search(r",\s*(?:con\s*=\s*)?(?:(\w+)\s*(?=,|$)|(?=\w+\s*\.|create_engine|\w{0,2}['\"]))", args)
        if not target:
            return m.group(0)
        name = target.group(1)
        if not name:
            return ".to_local(" if LOCAL_TARGET.match(args, target.end()) else m.group(0)
        if name not in local:
            sets = [s.end() for s in re.finditer(rf"(?<![\w.]){name}\s*=(?!=)\s*", plain)]
            local[name] = (times_set(plain, name) == len(sets) > 0
                           and all(LOCAL_TARGET.match(plain, at) for at in sets))
        return ".to_local(" if local[name] else m.group(0)
    return TO_SQL.sub(swap, text)


def connections_opened(text):
    # How many different connections the code opens, and whether one gets its
    # connection string from outside the code. Two connect(cs) calls are
    # one, when cs is set once. So are two engine.connect() calls. An engine and
    # the connect() on it are one. An engine nothing connects by name may be the
    # one that some other x.connect() uses, so the larger of those counts is added.
    once, seen, known, outside = {}, set(), {}, False
    count = made = other = 0
    by_name = set()
    engines = {n.lower() for n in {m.group(1) for m in ENGINE.finditer(text)} 
               if times_set(text, n, parameters=True) == 1}
    own_connect = re.search(r"\bdef\s+connect\s*\(\s*\)", text) and not re.search(
        r"\bimport\b[^\r\n]*\bconnect\b|(?<![\w.])connect\s*=(?!=)", text)
    for m in OPENS.finditer(text):
        owner = (m.group("owner") or "").lower()
        if owner in engines:
            by_name.add(owner)
            continue
        if owner in OTHER_DATABASES \
                or re.search(r"\bdef\s+$", text[max(0, m.start() - 10):m.start()]) \
                or (own_connect and not owner and m.group("py") == ""):
            continue
        name = None
        if m.group("engine"):
            args = call_args(text, text.index("(", m.end("engine")) + 1) or ""
            creator = CREATOR.search(args)
            # An engine with a creator opens through it, and that connect() is counted.
            if creator and (creator.group("direct") or re.search(
                    rf"\bdef\s+{creator.group('name')}\s*\(\s*\)[^:\n]*:\s*(?:return\s+)?" + _DRIVER_CONNECT, text)):
                continue
            quoted = "odbc_connect" in args and re.search(r"\bquote(?:_plus)?\s*\(\s*(\w+)\s*\)", args)
            name = quoted and quoted.group(1)
        name = name or m.group("py") or m.group("ps") or (m.group("owner") if m.group("py") == "" else None)
        outside = outside or is_outside(text, m.end(), known)
        if name:
            key = name.lower()
            if key not in once:
                once[key] = set_once(text, name)
                outside = outside or from_outside(text, name, known)
            if once[key] and key in seen:
                continue
            seen.add(key)
        if m.group("engine"):
            made += 1
        elif m.group("py") == "":
            other += 1
        else:
            count += 1
    return count + max(made, other + len(by_name)), outside


def driver_calls(text):
    # One server list per connection string in code that uses a driver. A
    # server it can't read counts as prod (an empty list), the same as a
    # sqlcmd with no -S.
    calls = []
    # A string the code never uses still has to name the copy, but it doesn't
    # stand for a connection. Nor does url.set(host='X'), which changes a URL
    # that is already counted.
    extra, counts = [], {}
    in_host_call = set()

    def add(servers, at):
        (extra if never_used(text, at, counts) else calls).append(servers)

    for call in HOST_CALL.finditer(text):
        inside = call_args(text, call.end()) or ""
        args = [m for m in HOST_ARG.finditer(inside) if not m.group("text")]
        in_host_call.update(call.end() + m.start() for m in args)
        if any(m.group(0) != "**" for m in args):
            names = [m.group("a") or m.group("b") for m in args]
            # pymssql.connect('X', host='Y'): the first argument is a server too.
            if "connect" in call.group(0).lower() and not re.match(r"\s*(?:\w+\s*=|\*\*)", inside):
                names = [None]
            names = names if all(names) else []
            if call.group("set"):
                extra.append(names)
            else:
                add(names, call.end())

    def only_one_choice(m):
        # False when the literal is one of two values, and the code picks.
        before = text[max(0, m.start() - 300):m.start()]
        return not (FALLBACK.search(before) or ELSE.search(before) or CHOICE.match(text, m.end()))

    for m in CONN_SERVER.finditer(text):
        value = m.group(1).strip()
        if not only_one_choice(m):
            calls.append([])
            continue
        if m.start() in in_host_call:
            continue  # pymssql.connect(server='X'), read below
        var = PS_VAR.match(value)
        if var:
            add(ps_var_values(text, var.group(1) or var.group(2)) or [], m.start())
        elif value and not re.search(r"[$`{}%+(]", value):
            add([value], m.start())
        else:
            calls.append([])
    for m in URL_SERVER.finditer(text):
        name = m.group(1)
        if name:
            add([] if re.search(r"[$`{}%+(]", name) or not only_one_choice(m) else [name], m.start())
    # More connections opened than connection strings: the rest count as prod.
    count, outside = connections_opened(text)
    calls += [[] for _ in range(max(count - len(calls), int(outside)))]
    return calls + extra or [[]]


def python_edits_notes(words, part, bodies):
    # python3 - args <<'EOF', where the code can only read and write files and names a .md or .txt file.
    if not re.match(r"(?:python(?:3(?:\.\d+)?)?|py)$", words[0]) or "_RUNS__" in part or RUNS_INSIDE.search(part):
        return False
    if len(words) < 2 or not (words[1] == "-" or words[1].startswith("<<")):
        return False
    code = "\n".join(bodies[int(n)] for n in re.findall(r"<<__BODY_(\d+)_", part))
    return bool(re.search(r"\.(?:md|txt)['\"]", code) and not PY_STARTS.search(code) and not uses_driver(code)
                and all(PY_SAFE_IMPORT.fullmatch(m.group(0)) for m in PY_IMPORT.finditer(code)))


def only_writes_notes(command):
    # True when each mention of sqlcmd is text that echo, printf, cat <<EOF or python <<EOF puts in a .md or .txt file,
    # and the rest of the command runs nothing that could send it.
    bodies, lines, rest = [], [], command.split("\n")

    def heredoc(m):
        body = []
        while rest:
            line = rest.pop(0)
            if (line.lstrip("\t") if m.group(1) else line).rstrip("\r") == m.group(3):
                break
            body.append(line)
        bodies.append("\n".join(body))
        return f"<<__BODY_{len(bodies) - 1}_{'OK' if m.group(2) or not RUNS_INSIDE.search(bodies[-1]) else 'RUNS'}__"

    while rest:
        lines.append(HEREDOC.sub(heredoc, rest.pop(0)))
    parts, other, notes = split_commands("\n".join(lines), "bash"), "", 0
    for k, (_, part) in enumerate(parts):
        words = split_words(part, "bash")
        targets = [dequote(re.sub(r"^\d?>>?", "", w) or words[j + 1], "bash") for j, w in enumerate(words)
                   if re.match(r"\d?>>?(?!&)", w) and (j + 1 < len(words) or not re.match(r"\d?>>?$", w))]
        # What is in single quotes, or has a backslash before it, doesn't run.
        live = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"|\\.",
                      lambda m: re.sub(r"\\.", "", m.group(0)) if m.group(0)[0] == '"' else "", part, flags=re.DOTALL)
        piped = parts[k + 1:k + 2] and parts[k + 1][0] == "|"
        if (words[0] in ("echo", "printf", "cat") and targets and not piped and "_RUNS__" not in part
                and all(re.search(r"\.(?:md|txt)$|^/dev/null$", t) for t in targets) and not RUNS_INSIDE.search(live)):
            notes += 1
        elif not piped and not targets and python_edits_notes(words, part, bodies):
            notes += 1
        else:
            other += "\n" + part + "\n".join(bodies[int(n)] for n in re.findall(r"<<__BODY_(\d+)_", part))
    return bool(notes) and not (SENDS_SQL.search(other) or uses_driver(other) or CAN_RUN_NOTES.search(other))


def script_texts(command, base):
    # The code of each .ps1 or .py file the command names, when that code uses
    # a driver. It looks in every folder the command changes to. A file it can't
    # read is skipped: it may not be a script the command runs at all, and a
    # file that only exists later can't be checked.
    texts = []
    command = re.sub(r"[\\`]\r?\n", " ", command)
    bases = [base]
    for m in CHANGES_DIR.finditer(command):
        bases += [resolve(m.group(1).strip("\"'"), b) for b in [base] + bases[-1:]]
    seen = set()
    for m in RUNS_SCRIPT.finditer(command):
        path = m.group("path").strip("\"'")
        if "$" in path and not re.match(r"^\$env:\w+", path, re.IGNORECASE):
            continue
        for full in dict.fromkeys(resolve(path, b) for b in bases):
            if full in seen:
                continue
            seen.add(full)
            try:
                with open(full, "rb") as f:
                    raw = f.read(4 * 1024 * 1024)
            except OSError:
                continue
            enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
            text = raw.decode(enc, errors="replace")
            if uses_driver(text):
                texts.append(text)
    return texts


def uses_driver(text):
    # Code that names a driver and connects with it: a connection string, or
    # a URL in a string, or an Open(), connect() or create_engine() call.
    return bool(DRIVER.search(text) and (CONN_SERVER.search(text) or URL_USED.search(text) or CONNECTS.search(text)))


def read_text(path):
    # SSMS can save a script as UTF-16.
    with open(path, "rb") as f:
        raw = f.read()
    enc = "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
    return raw.decode(enc, errors="replace").replace("\r\n", "\n")


def read_sources(paths, bases, needed, written, unread):
    # The files a cat or a script was given. Some words may not be files, so
    # it only complains about a .sql file, or when it can read none of them.
    texts, missing = [], []
    for path in paths:
        for p in dict.fromkeys(resolve(path, b) for b in bases):
            try:
                if p in written:
                    texts.append("")
                    break
                if os.path.isfile(p):
                    texts.append(read_text(p))
                    break
            except (OSError, ValueError):
                pass
        else:
            missing.append(path)
    if needed and missing and (not texts or any(p.lower().endswith(".sql") for p in missing)):
        unread += missing
    return texts


def read_sql(path, bases, written):
    tried = [resolve(path, b) for b in bases]
    for p in tried:
        try:
            return read_text(p)
        except OSError:
            pass
    if any(p in written for p in tried):
        # The command writes this file itself, so its SQL is in the command,
        # and the command gets checked.
        return ""
    deny(f"it couldn't read {path} to check it")


def spaced(text):
    # The text with a space for each \n, \t or `n. In a path (C:\db-update\run.ps1) the \r is
    # no escape, so there it only counts right before a SQL word.
    def swap(m):
        if not SQL_WORD.match(text, m.end()):
            word = re.split(r"[\s'\";,=()]", text[max(0, m.start() - 200):m.start()])[-1]
            if PATH_PART.search(word):
                return m.group(0)
        return " "
    return ESCAPED_SPACE.sub(swap, text)


def found_in(pattern, what, texts):
    # texts is the command with its .sql files, then each script it runs, each as written and
    # spaced(). INTO needs its SELECT in the same one: a query in the command says nothing
    # about a script's comments.
    return any(re.search(pattern, t, FLAGS) and (what != "SELECT INTO" or WRITES_INTO.search(t))
               for t in texts)


def main():
    try:
        data = json.loads(sys.stdin.buffer.read().decode("utf-8", errors="replace"))
    except Exception:
        sys.exit(0)

    global COPY_NOTE
    COPY_SCRIPTS[:], script_note = load_copy_scripts()
    unread = []
    tool = data.get("tool_name") or ""
    tool_input = data.get("tool_input") or {}
    script_sql = []

    if tool.startswith("mcp__"):
        sql = "\n".join(str(tool_input[k]) for k in MCP_SQL_FIELDS if tool_input.get(k))
        if not sql:
            sys.exit(0)
        servers = [str(tool_input[k]) for k in MCP_SERVER_FIELDS if tool_input.get(k)]
        calls = [servers]
    else:
        command = tool_input.get("command") or ""
        if tool != "PowerShell" and SENDS_SQL.search(command) and only_writes_notes(command):
            sys.exit(0)
        cwd = resolve(data.get("cwd") or os.getcwd(), os.getcwd())
        inline_driver = uses_driver(command)
        scripts = script_texts(command, cwd)
        sends = bool(SENDS_SQL.search(command) or inline_driver or scripts)
        if not sends and not re.search(r"\.(?:sql|sh|bash)\b|\s-[Qi]\s", command, re.IGNORECASE):
            sys.exit(0)
        shell = "ps" if tool == "PowerShell" else "bash"
        found = {"calls": [], "files": [], "written": set(), "bases": [], "sources": [], "handed": []}
        try:
            analyze(command, shell, cwd, found)
        except Exception:
            if sends:
                raise
            sys.exit(0)
        if not sends and not found["handed"]:
            sys.exit(0)
        if SA_LOGIN.search(command) or any(SA_LOGIN.search(s) for s in scripts):
            deny("connecting as sa")
        calls = list(found["calls"])
        # It mentions sqlcmd, but not where we could find the call. Assume prod.
        if SENDS_SQL.search(command) and not calls:
            calls = [[]]
        # Code that opens its own connection: one call per connection string.
        if inline_driver:
            calls += driver_calls(command)
        sql = without_local_to_sql(command) if inline_driver else command if sends else "\n".join(found["handed"])
        for text in scripts:
            calls += driver_calls(text)
            script_sql.append(without_local_to_sql(text))
        bases = list(dict.fromkeys(found["bases"] + [cwd]))
        todo, seen = list(found["files"]), set()
        todo += [(m.group(1), bases) for m in INCLUDE.finditer(command)]
        for paths, where, needed in found["sources"]:
            for text in read_sources(paths, where, needed, found["written"], unread):
                sql += "\n" + text
                todo += [(m.group(1), bases) for m in INCLUDE.finditer(text)]
        while todo:
            path, where = todo.pop(0)
            path = path.strip("\"'")
            if (path, tuple(where)) in seen or len(seen) > 50:
                continue
            seen.add((path, tuple(where)))
            text = read_sql(path, where, found["written"])
            sql += "\n" + text
            # sqlcmd's :r pulls in another file.
            todo += [(m.group(1), bases) for m in INCLUDE.finditer(text)]

    texts = [sql] + script_sql
    sql = "\n".join(texts)
    # Both forms are checked, so spaced() can only block more.
    texts += [s for s in map(spaced, texts) if s not in texts]
    for pattern, what in NEVER:
        if found_in(pattern, what, texts):
            deny(f"{what} is never allowed")

    names, COPY_NOTE = load_copy_servers()
    COPY_NOTE = COPY_NOTE or script_note
    COPY_SERVERS[:] = [host(n) for n in names]

    # sqlcmd's :CONNECT switches servers mid-script, so count those too.
    switched = [m.group(1).strip("\"'") for m in CONNECT.finditer(sql)]

    # No server named means we don't know where it's going. Assume prod.
    on_copy = (all(servers and all(s is COPY or host(s) in COPY_SERVERS for s in servers) for servers in calls)
               and all(host(s) in COPY_SERVERS for s in switched))

    if not on_copy:
        if unread:
            deny(f"it couldn't read {', '.join(unread[:5])} to check it")
        for pattern, what in NOT_ON_PROD:
            if found_in(pattern, what, texts):
                if not COPY_SERVERS:
                    deny(f"{what} is blocked on every server, because no copy server is named{COPY_NOTE}. "
                         "Only a person names the copy. The sqlserver-write-guard README says how. "
                         "Don't create or edit that file or that setting yourself")
                deny(f"{what} is only allowed on the copy ({', '.join(COPY_SERVERS)}){COPY_NOTE}")

    sys.exit(0)


try:
    main()
except Exception as e:
    deny(f"the hook hit an error checking this command ({type(e).__name__}: {e})")
