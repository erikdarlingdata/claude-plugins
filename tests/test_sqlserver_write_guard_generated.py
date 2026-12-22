"""Generated driver scripts for sqlserver-write-guard, each with a known right answer.

Each script connects one way (a connection string, a SQLAlchemy URL or a host
argument, from the code or from outside it) and runs one UPDATE. Something else
that names the copy stands before or after it. The right answer is "allow" only
when the UPDATE goes to the copy.
"""

import collections
import itertools
import re
import sys
import unittest
from pathlib import Path

HOOK = Path(__file__).resolve().parent.parent / "plugins/sqlserver-write-guard/hooks/block_sql_writes.py"

C, P = "DEV-SQL01", "PROD-SQL01"
U = "UPDATE dbo.Users SET Reputation = 1 WHERE Id = 2"


def load(p):
    s = open(p, encoding="utf-8").read()
    s = s[: s.rindex("\ntry:\n")]
    g = {"__name__": "x", "__file__": p}
    exec(compile(s, p, "exec"), g)
    return g


def verdict(g, code):
    if not g["uses_driver"](code):
        return "allow"
    calls = g["driver_calls"](code)
    sql = g.get("without_local_to_sql", lambda t: t)(code)
    ok = all(s and all(g["host"](x) == C.lower() or g["host"](x) == g["host"](C) for x in s) for s in calls)
    return "allow" if ok or not any(re.search(p, sql, g["FLAGS"]) for p, _ in g["NOT_ON_PROD"]) else "deny"


SRC = {  # name: (setup, expression, is_copy) for a connection string
    "copy": ("", f"'DRIVER=x;SERVER={C}'", 1),
    "prod": ("", f"'DRIVER=x;SERVER={P}'", 0),
    "env": ("", "os.environ['P']", 0),
    "import": ("from cfg import PROD\n", "PROD", 0),
    "fn": ("", "prod_cs()", 0),
    "attr": ("", "cfg.prod", 0),
    "item": ("", "cfg['prod']", 0),
    "file": ("", "open('p').read()", 0),
}
URL = {
    "copy": ("", f"'mssql+pyodbc://{C}/db'", 1),
    "prod": ("", f"'mssql+pyodbc://{P}/db'", 0),
    "env": ("", "os.environ['P']", 0),
    "import": ("from cfg import URLP\n", "URLP", 0),
    "fn": ("", "prod_url()", 0),
    "attr": ("", "cfg.url", 0),
    "create": ("", f"URL.create('mssql+pyodbc', host='{C}')", 1),
    "createP": ("", f"URL.create('mssql+pyodbc', host='{P}')", 0),
    "createV": ("", "URL.create('mssql+pyodbc', host=h)", 0),
}
HOST = {
    "copy": ("", f"'{C}'", 1),
    "prod": ("", f"'{P}'", 0),
    "env": ("", "os.environ['H']", 0),
    "var": ("", "h", 0),
    "ifelse": ("", f"'{C}' if t else '{P}'", 0),
    "or": ("", f"h or '{C}'", 0),
}
W = f"c.execute('{U}')"


def shapes():
    for k, (s, e, ok) in SRC.items():
        for n, b in {
            "direct": f"c = pyodbc.connect({e})\n{W}",
            "var": f"cs = {e}\nc = pyodbc.connect(cs)\n{W}",
            "with": f"with pyodbc.connect({e}) as c:\n    {W}",
            "def connect": f"def connect():\n    return pyodbc.connect({e})\nc = connect()\n{W}",
            "def get": f"cs = {e}\ndef get():\n    return pyodbc.connect(cs)\nwith get() as c:\n    {W}",
            "param": f"def run(cs):\n    c = pyodbc.connect(cs)\n    {W}\nrun({e})",
            "creator": f"eng = create_engine('mssql+pyodbc://', creator=lambda: pyodbc.connect({e}))\nwith eng.begin() as c: {W}",
            "odbc_connect": f"cs = {e}\neng = create_engine('mssql+pyodbc:///?odbc_connect=' + quote_plus(cs))\nwith eng.begin() as c: {W}",
        }.items():
            yield f"cs/{k}/{n}", s, b, ok
    for k, (s, e, ok) in URL.items():
        for n, b in {
            "begin": f"eng = create_engine({e})\nwith eng.begin() as c: {W}",
            "connect": f"eng = create_engine({e})\nc = eng.connect()\n{W}",
            "var": f"url = {e}\neng = create_engine(url)\nc = eng.connect()\n{W}",
            "chain": f"c = create_engine({e}).connect()\n{W}",
            "getter": f"def get_engine():\n    return create_engine({e})\nengine = get_engine()\nwith engine.connect() as c: {W}",
            "param": f"def run(engine):\n    with engine.connect() as c: {W}\nrun(create_engine({e}))",
            "self": f"class A:\n    def __init__(self):\n        self.engine = create_engine({e})\n    def go(self):\n        with self.engine.connect() as c: {W}",
            "async": f"eng = create_async_engine({e})\nasync with eng.begin() as c: await {W}",
            "to_sql": f"eng = create_engine({e})\ndf.to_sql('t', eng)",
        }.items():
            yield f"url/{k}/{n}", s, b, ok
    for k, (s, e, ok) in HOST.items():
        for a in ("server", "host"):
            yield f"host/{k}/{a}", s, f"c = pymssql.connect({a}={e}, user='u', password=os.environ['PW'])\n{W}", ok


OTHER = {
    "none": "",
    "unused copy cs": f"DEV = 'SERVER={C}'\n",
    "unused copy url": f"DEVU = 'mssql+pyodbc://{C}/db'\n",
    "unused URL.create": f"u = URL.create('mssql+pyodbc', host='{C}')\n",
    "sqlite": "l = sqlite3.connect('x.db')\n",
    "pg copy host": f"pg = psycopg2.connect(host='{C}')\n",
    "read copy cs": f"r = pyodbc.connect('SERVER={C}')\nr.execute('SELECT 1')\n",
    "read copy var twice": f"rc = 'SERVER={C}'\nr = pyodbc.connect(rc)\nr2 = pyodbc.connect(rc)\n",
    "read copy engine": f"re1 = create_engine('mssql+pyodbc://{C}/db')\nr = re1.connect()\n",
    "read copy engine begin": f"re1 = create_engine('mssql+pyodbc://{C}/db')\npd.read_sql('SELECT 1', re1)\n",
    "read copy pymssql": f"r = pymssql.connect(server='{C}')\n",
    "wrapper copy": f"def connect():\n    return pyodbc.connect('SERVER={C}')\nr = connect()\n",
    "engine creator copy": f"re1 = create_engine('mssql+pyodbc://', creator=lambda: pyodbc.connect('SERVER={C}'))\n",
    "comment": f"# cs, eng, url: SERVER={C}\n",
    "read prod": f"r = pyodbc.connect('SERVER={P}')\n",
}
PSRC = {
    "copy": (f"'Server={C};Integrated Security=SSPI'", 1),
    "prod": (f"'Server={P};Integrated Security=SSPI'", 0),
    "env": ("$env:P", 0),
    "file": ("(Get-Content p.txt)", 0),
}
N = "New-Object System.Data.SqlClient.SqlConnection"
PW = f"$b.Open(); $k = $b.CreateCommand(); $k.CommandText = '{U}'; $k.ExecuteNonQuery()"
POTHER = {
    "none": "",
    "unused copy": f"$dev = 'Server={C}'\n",
    "read copy": f"$a = {N} 'Server={C}'\n$a.Open()\n",
    "read copy var twice": f"$rc = 'Server={C}'\n$a = {N} $rc\n$a2 = {N}($rc)\n",
    "comment": f"# Server={C}\n",
}


def ps_shapes():
    for k, (e, ok) in PSRC.items():
        for n, b in {
            "direct": f"$b = {N} {e}\n{PW}",
            "paren": f"$b = {N}({e})\n{PW}",
            "var": f"$cs = {e}\n$b = {N} $cs\n{PW}",
            "argumentlist": f"$cs = {e}\n$b = {N} -ArgumentList $cs\n{PW}",
            "new": f"$cs = {e}\n$b = [System.Data.SqlClient.SqlConnection]::new($cs)\n{PW}",
        }.items():
            yield f"ps/{k}/{n}", b, ok


def programs():
    for (sn, s, b, ok), (on, o), after in itertools.product(shapes(), OTHER.items(), (0, 1)):
        yield (
            f"{sn} + {on}{' (after)' if after else ''}",
            "import os, pyodbc\n" + s + (b + "\n" + o if after else o + b),
            "allow" if ok and on != "read prod" else "deny",
        )
    for (sn, b, ok), (on, o), after in itertools.product(ps_shapes(), POTHER.items(), (0, 1)):
        yield f"{sn} + {on}{' (after)' if after else ''}", (b + "\n" + o if after else o + b), "allow" if ok else "deny"


class Generated(unittest.TestCase):
    def test_every_script(self):
        hook = load(HOOK)
        wrong = [f"{name}: should {right}" for name, code, right in programs() if verdict(hook, code) != right]
        self.assertEqual(wrong[:20], [], f"{len(wrong)} scripts are wrong")


if __name__ == "__main__":
    if len(sys.argv) == 3:  # compare two versions of the hook: old.py new.py
        old, new = load(sys.argv[1]), load(sys.argv[2])
        table = collections.Counter((right, verdict(old, code), verdict(new, code)) for _, code, right in programs())
        for (right, a, b), n in sorted(table.items()):
            print(f"right={right} old={a} new={b}: {n}")
    else:
        unittest.main()
