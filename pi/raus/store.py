"""Everything the connection program has to remember, in one small database that survives a power cut."""
import contextlib
import json
import os
import sqlite3
import time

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

DAY = 86400


class Store:
    """The file api.db in the data folder. Every change is on the disk before the next line runs."""

    def __init__(self, folder):
        os.makedirs(folder, exist_ok=True)
        self.path = os.path.join(folder, 'api.db')
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA synchronous=FULL')
        self.db.executescript(SCHEMA)
        if os.name != 'nt':
            os.chmod(self.path, 0o600)                     # only the owner of the Pi may read it

    # ---- rows
    def all(self, query, *values):
        return [dict(row) for row in self.db.execute(query, values)]

    def one(self, query, *values):
        row = self.db.execute(query, values).fetchone()
        return dict(row) if row else None

    def run(self, query, *values):
        return self.db.execute(query, values)

    def put(self, table, **columns):
        """A new row."""
        names, marks = ','.join(columns), ','.join('?' * len(columns))
        self.db.execute(f'INSERT INTO {table} ({names}) VALUES ({marks})', tuple(columns.values()))

    @contextlib.contextmanager
    def together(self):
        """Several changes that must happen all, or not at all."""
        self.db.execute('BEGIN')
        try:
            yield
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    # ---- single things to remember, by name
    def get(self, key, default=None):
        row = self.one('SELECT v FROM kv WHERE k=?', key)
        return json.loads(row['v']) if row else default

    def set(self, key, value):
        self.db.execute('INSERT INTO kv VALUES (?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v', (key, json.dumps(value)))

    # ---- the log that the owner can read on the machine
    def note(self, who, what, ok=True):
        self.put('log', at=time.time(), who=str(who)[:80], what=str(what)[:300], ok=int(ok))

    def tidy(self):
        """Forgets what is too old to matter."""
        now = time.time()
        self.run('DELETE FROM commands WHERE at<?', now - 7 * DAY)
        self.run('DELETE FROM events WHERE at<? OR seq <= (SELECT max(seq) FROM events) - 50000', now - 90 * DAY)
        self.run('DELETE FROM log WHERE n <= (SELECT max(n) FROM log) - 20000')
