from zetta.storage.workspace import Workspace
from zetta.providers.local import ZAMError
import json
import sqlite3
import re
from pathlib import Path
from functools import lru_cache


@lru_cache(maxsize=1)
def encoding():
    import tiktoken
    return tiktoken.get_encoding("o200k_base")


def tokens(text):
    return len(encoding().encode_ordinary(text))


def cost(messages):
    return sum(tokens(m["content"])+4+(tokens(json.dumps(m["tool_calls"])) if "tool_calls" in m else 0) for m in messages)+3


def short(text, n):
    ids = encoding().encode_ordinary(text)
    return text if len(ids)<=n else encoding().decode(ids[:n-1],errors="ignore")+"…"


class Memory:
    def __init__(self, path=":memory:"):
        self.workspace = Workspace(path)
        self.db = sqlite3.connect(path,timeout=2)
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS profiles(scope TEXT PRIMARY KEY, data TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS turns(id INTEGER PRIMARY KEY, scope TEXT, session TEXT,
            question TEXT, answer TEXT);
        CREATE INDEX IF NOT EXISTS by_scope ON turns(scope,session,id);
        """)

    def load(self, scope):
        row = self.db.execute("SELECT data FROM profiles WHERE scope=?",(scope,)).fetchone()
        if row:
            data = json.loads(row[0])
            data["roles"] = self.workspace.roles(scope, data.get("roles", {}))
            return data
        return {"current":"main","sessions":{"main":{"last":0,"summary":"","role":""}},
                "roles":self.workspace.roles(scope, {}),"facts":[],"limit":8192,"usage":{},"routes":{
                "chat":"demo-chat","code":"demo-code","translate":"demo-fast","rewrite":"demo-fast"}}

    def save(self, scope, profile, pair=None, clear=False):
        with self.db:
            keys = (scope,profile["current"])
            if clear:
                self.db.execute("DELETE FROM turns WHERE scope=? AND session=?",keys)
            if pair:
                self.db.execute("INSERT INTO turns(scope,session,question,answer) VALUES(?,?,?,?)",
                                (*keys,*pair))
            self.db.execute("INSERT OR REPLACE INTO profiles VALUES (?,?)",
                            (scope,json.dumps({k:v for k,v in profile.items() if k!="roles"},ensure_ascii=False)))

    def recent(self, scope, name, last):
        return self.db.execute("SELECT id,question,answer FROM turns WHERE scope=? AND session=? AND id>? ORDER BY id",
                               (scope,name,last)).fetchall()

    def search(self, scope, name, needle):
        rows=self.db.execute("SELECT id,question,answer FROM turns WHERE scope=? AND session=? ORDER BY id DESC",
                             (scope,name))
        hits=[]
        for i,q,a in rows:
            if needle.casefold() in (q+" "+a).casefold():
                hits.append(f"#{i}  {q[:110]} → {a[:80]}")
                if len(hits)>=5:
                    break
        return hits
