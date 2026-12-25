"""Everything the API has to remember, in one small database that survives a power cut."""
import sqlite3, json, os, time
SCHEMA = """
CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS clients (id TEXT PRIMARY KEY, kind TEXT, name TEXT, address TEXT, socket TEXT, account TEXT, rights TEXT, key_hash TEXT, created REAL, seen REAL, acked INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS events (seq INTEGER PRIMARY KEY AUTOINCREMENT, id TEXT UNIQUE, type TEXT, at REAL, need TEXT, owner TEXT, data TEXT);
CREATE TABLE IF NOT EXISTS batches (id TEXT PRIMARY KEY, owner TEXT, name TEXT, ref TEXT, meta TEXT, profile TEXT, outcome TEXT, started REAL, ended REAL, data TEXT, created REAL, item TEXT);
CREATE TABLE IF NOT EXISTS queue (id TEXT PRIMARY KEY, pos REAL, owner TEXT, name TEXT, ref TEXT, meta TEXT, profile TEXT, settings TEXT, created REAL);
CREATE TABLE IF NOT EXISTS commands (client TEXT, id TEXT, hash TEXT, status INTEGER, body TEXT, at REAL, PRIMARY KEY (client, id));
CREATE TABLE IF NOT EXISTS log (n INTEGER PRIMARY KEY AUTOINCREMENT, at REAL, who TEXT, what TEXT, ok INTEGER);
CREATE INDEX IF NOT EXISTS batches_at ON batches(created);
"""
class Store:
    def __init__(s, folder):
        os.makedirs(folder, exist_ok=True); s.path = os.path.join(folder, 'api.db'); s.db = sqlite3.connect(s.path, isolation_level=None); s.db.row_factory = sqlite3.Row
        s.db.execute('PRAGMA journal_mode=WAL'); s.db.execute('PRAGMA synchronous=FULL'); s.db.executescript(SCHEMA)
        if os.name != 'nt': os.chmod(s.path, 0o600)
    def all(s, q, *a): return [dict(r) for r in s.db.execute(q, a)]
    def one(s, q, *a): r = s.db.execute(q, a).fetchone(); return dict(r) if r else None
    def run(s, q, *a): return s.db.execute(q, a)
    def put(s, table, **k): s.db.execute(f"INSERT INTO {table} ({','.join(k)}) VALUES ({','.join('?' * len(k))})", tuple(k.values()))
    def get(s, k, d=None): r = s.one('SELECT v FROM kv WHERE k=?', k); return json.loads(r['v']) if r else d
    def set(s, k, v): s.db.execute('INSERT INTO kv VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v', (k, json.dumps(v)))
    def note(s, who, what, ok=True): s.put('log', at=time.time(), who=str(who)[:80], what=str(what)[:300], ok=int(ok))
    def tidy(s):
        n = time.time(); s.run('DELETE FROM commands WHERE at<?', n - 7 * 86400); s.run('DELETE FROM events WHERE at<? OR seq <= (SELECT max(seq) FROM events) - 50000', n - 90 * 86400); s.run('DELETE FROM log WHERE n <= (SELECT max(n) FROM log) - 20000')
