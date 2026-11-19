"""Serialized SQLite storage and ordered, transactional migrations."""
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import sqlite3
import threading


def now():
    return datetime.now().astimezone().isoformat(timespec='seconds')


SCHEMA = [
    """CREATE TABLE users(id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL,
    display_name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN('operator','admin')),
    password_hash TEXT NOT NULL, must_change_password INTEGER NOT NULL DEFAULT 1,
    disabled INTEGER NOT NULL DEFAULT 0, failed_count INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT, created_at TEXT NOT NULL, last_login_at TEXT)""",
    """CREATE TABLE sessions(token_hash TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users,
    created_at TEXT, last_seen TEXT, ip TEXT, user_agent TEXT)""",
    """CREATE TABLE batches(id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users,
    status TEXT NOT NULL CHECK(status IN('open','closed')), created_at TEXT, closed_at TEXT)""",
    """CREATE TABLE documents(id INTEGER PRIMARY KEY, batch_id INTEGER NOT NULL REFERENCES batches,
    user_id INTEGER NOT NULL REFERENCES users, name TEXT NOT NULL, category TEXT NOT NULL DEFAULT '未分类',
    page_count INTEGER NOT NULL, review_status TEXT NOT NULL DEFAULT 'pending'
    CHECK(review_status IN('pending','reviewed')), reviewed_at TEXT, fields_json TEXT NOT NULL DEFAULT '[]',
    checklist_json TEXT NOT NULL DEFAULT '[]', export_count INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1, created_at TEXT, updated_at TEXT, deleted_at TEXT)""",
    """CREATE TABLE pages(id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL REFERENCES documents,
    page_no INTEGER NOT NULL, image_path TEXT, image_mime TEXT, image_bytes INTEGER, image_sha256 TEXT,
    image_purged_at TEXT, status TEXT NOT NULL CHECK(status IN
    ('waiting','queued','recognizing','done','empty','truncated','failed','cancelled')),
    model_text TEXT, text TEXT, finish_reason TEXT, latency_ms INTEGER, error_code TEXT,
    error_message TEXT, attempts INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1,
    updated_at TEXT, UNIQUE(document_id,page_no))""",
    """CREATE TABLE audit_log(id INTEGER PRIMARY KEY, time TEXT NOT NULL, user_id INTEGER,
    username TEXT, ip TEXT, action TEXT NOT NULL, batch_id INTEGER, document_id INTEGER,
    page_no INTEGER, detail_json TEXT NOT NULL DEFAULT '{}')""",
    'CREATE TABLE settings(key TEXT PRIMARY KEY, value TEXT NOT NULL)',
    'CREATE INDEX documents_owner ON documents(user_id,created_at)',
    'CREATE INDEX pages_status ON pages(status)',
    'CREATE INDEX sessions_user ON sessions(user_id)',
    'CREATE INDEX audit_time ON audit_log(time)',
    "CREATE UNIQUE INDEX batches_one_open ON batches(user_id) WHERE status='open'",
]


class Database:
    def __init__(self, data_dir):
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / 'ocr.db'
        self.lock = threading.RLock()
        self._depth = 0
        self._closed = False
        self.conn = sqlite3.connect(str(self.path), timeout=5, check_same_thread=False,
                                    isolation_level=None)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute('PRAGMA journal_mode=WAL')
        self.conn.execute('PRAGMA foreign_keys=ON')
        self.conn.execute('PRAGMA busy_timeout=5000')
        try:
            self.migrate()
        except BaseException:
            self.conn.close()
            self._closed = True
            raise

    def migrate(self):
        with self.transaction():
            self.conn.execute('CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL)')
            row = self.conn.execute('SELECT MAX(version) FROM schema_version').fetchone()
            version = row[0] or 0
            if version > 3:
                raise ValueError('数据库版本高于当前程序支持的版本')
            if version < 1:
                for statement in SCHEMA:
                    self.conn.execute(statement)
                self.conn.execute('INSERT INTO schema_version(version) VALUES (?)', (1,))
            if version < 2:
                self.conn.execute('CREATE TABLE favorites(user_id INTEGER NOT NULL REFERENCES users, '
                                  'document_id INTEGER NOT NULL REFERENCES documents, created_at TEXT, '
                                  'PRIMARY KEY(user_id,document_id))')
                self.conn.execute('UPDATE schema_version SET version=2')
            if version < 3:
                self.conn.execute("""CREATE TABLE model_profiles(
                    id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL,
                    protocol TEXT NOT NULL CHECK(protocol IN('openai','anthropic')),
                    base_url TEXT NOT NULL, api_key TEXT NOT NULL DEFAULT '', model TEXT NOT NULL,
                    prompt TEXT NOT NULL, max_tokens INTEGER NOT NULL, temperature REAL,
                    extra_headers_json TEXT NOT NULL DEFAULT '{}',
                    extra_body_json TEXT NOT NULL DEFAULT '{}', created_at TEXT, updated_at TEXT)""")
                self.conn.execute('ALTER TABLE pages ADD COLUMN model_label TEXT')
                self.conn.execute('UPDATE schema_version SET version=3')

    @contextmanager
    def transaction(self):
        with self.lock:
            outer = self._depth == 0
            if outer:
                self.conn.execute('BEGIN IMMEDIATE')
            else:
                self.conn.execute('SAVEPOINT nested_{}'.format(self._depth))
            depth = self._depth
            self._depth += 1
            try:
                yield self.conn
            except BaseException:
                if outer:
                    self.conn.rollback()
                else:
                    self.conn.execute('ROLLBACK TO nested_{}'.format(depth))
                    self.conn.execute('RELEASE nested_{}'.format(depth))
                raise
            else:
                if outer:
                    self.conn.commit()
                else:
                    self.conn.execute('RELEASE nested_{}'.format(depth))
            finally:
                self._depth -= 1

    def execute(self, sql, args=()):
        with self.lock:
            return self.conn.execute(sql, args)

    def query(self, sql, args=()):
        with self.lock:
            return [dict(row) for row in self.conn.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        with self.lock:
            row = self.conn.execute(sql, args).fetchone()
            return dict(row) if row is not None else None

    def close(self):
        with self.lock:
            if not self._closed:
                self.conn.close()
                self._closed = True
