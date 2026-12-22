"""Serialized SQLite storage and ordered, transactional migrations."""
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
import sqlite3
import threading
import re
import ssl
import sys

# SQLite aliases preserve existing callers while both dialects expose one API.
IntegrityError = sqlite3.IntegrityError
OperationalError = sqlite3.OperationalError
Error = sqlite3.Error


def is_busy(exc):
    return isinstance(exc, OperationalError) and (
        bool(exc.args) and exc.args[0] in (1205, 1213) or
        any(word in str(exc).lower() for word in ('locked', 'busy')))


def mysql_sql(sql):
    """Translate parameter markers, preserving quoted strings and SQL comments."""
    result, quote, i = [], None, 0
    while i < len(sql):
        char = sql[i]
        if quote:
            result.append('%%' if char == '%' else char)
            if char == '\\' and i + 1 < len(sql):
                i += 1
                result.append('%%' if sql[i] == '%' else sql[i])
            elif char == quote:
                if i + 1 < len(sql) and sql[i + 1] == quote:
                    result.append(quote)
                    i += 1
                else:
                    quote = None
        elif char in ("'", '"', '`'):
            quote = char
            result.append(char)
        elif sql.startswith('/*', i) or sql.startswith('--', i) or char == '#':
            end = sql.find('*/', i + 2) + 2 if sql.startswith('/*', i) else sql.find('\n', i)
            if end < i:
                end = len(sql)
            result.append(sql[i:end].replace('%', '%%'))
            i = end
            continue
        else:
            result.append('%s' if char == '?' else '%%' if char == '%' else char)
        i += 1
    return ''.join(result)


def identifier(value):
    if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', value):
        raise ValueError('Invalid SQL identifier')
    return '`' + value + '`'


class SqliteDialect:
    backend = 'sqlite'

    def connect(self, path):
        conn = sqlite3.connect(str(path), timeout=5, check_same_thread=False, isolation_level=None)
        conn.row_factory = sqlite3.Row
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA foreign_keys=ON')
        conn.execute('PRAGMA busy_timeout=5000')
        return conn

    def execute(self, conn, sql, args):
        return conn.execute(sql, args)


class MysqlDialect:
    backend = 'mysql'

    def __init__(self, config):
        vendor = str(Path(__file__).resolve().parent / '_vendor')
        if vendor not in sys.path:
            sys.path.insert(0, vendor)
        import pymysql
        self.driver = pymysql
        context = None
        if config.mysql_ssl:
            context = ssl.create_default_context(cafile=config.mysql_ssl_ca or None)
            if not config.mysql_ssl_ca:
                context.check_hostname = False
                context.verify_mode = ssl.CERT_NONE
        self.options = dict(host=config.mysql_host, port=config.mysql_port,
                            user=config.mysql_user, password=config.mysql_password,
                            database=config.mysql_database, charset='utf8mb4', autocommit=True,
                            cursorclass=pymysql.cursors.DictCursor, connect_timeout=5,
                            ssl=context, ssl_disabled=not config.mysql_ssl,
                            init_command='SET SESSION TRANSACTION ISOLATION LEVEL READ COMMITTED')

    def connect(self, path):
        try:
            return self.driver.connect(**self.options)
        except Exception as exc:
            # 保留错误码与服务端原文便于排错（如 1045 账号或密码错误），原文中若含密码则替换掉。
            code = exc.args[0] if exc.args and isinstance(exc.args[0], int) else 0
            detail = exc.args[1] if len(exc.args) > 1 else str(exc) or type(exc).__name__
            detail = str(detail)
            if self.options['password']:
                detail = detail.replace(self.options['password'], '***')
            if 'cryptography' in detail:
                detail = '服务端用 caching_sha2_password 认证，需开启 mysql_ssl 或改用 mysql_native_password 账号'
            raise OperationalError('MySQL 连接失败（{}）：{}'.format(code, detail)) from None

    def execute(self, conn, sql, args):
        cursor = conn.cursor()
        try:
            cursor.execute(mysql_sql(sql), tuple(args))
            return cursor
        except BaseException:
            cursor.close()
            raise


class Result:
    """Buffered cursor result, so MySQL cursors are closed before releasing the lock."""
    def __init__(self, cursor):
        self.lastrowid, self.rowcount = cursor.lastrowid, cursor.rowcount
        self.rows = list(cursor.fetchall()) if cursor.description else []
        self.offset = 0
        cursor.close()

    def fetchone(self):
        if self.offset == len(self.rows):
            return None
        row = self.rows[self.offset]
        self.offset += 1
        return row

    def fetchall(self):
        rows = self.rows[self.offset:]
        self.offset = len(self.rows)
        return rows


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
    'CREATE TABLE settings(`key` TEXT PRIMARY KEY, value TEXT NOT NULL)',
    'CREATE INDEX documents_owner ON documents(user_id,created_at)',
    'CREATE INDEX pages_status ON pages(status)',
    'CREATE INDEX sessions_user ON sessions(user_id)',
    'CREATE INDEX audit_time ON audit_log(time)',
    "CREATE UNIQUE INDEX batches_one_open ON batches(user_id) WHERE status='open'",
]


MYSQL_SCHEMA = [
    """CREATE TABLE users(id INTEGER PRIMARY KEY AUTO_INCREMENT, username VARCHAR(255) UNIQUE NOT NULL,
    display_name MEDIUMTEXT NOT NULL, role VARCHAR(16) NOT NULL CHECK(role IN('operator','admin')),
    password_hash MEDIUMTEXT NOT NULL, must_change_password INTEGER NOT NULL DEFAULT 1,
    disabled INTEGER NOT NULL DEFAULT 0, failed_count INTEGER NOT NULL DEFAULT 0,
    locked_until VARCHAR(40), created_at VARCHAR(40) NOT NULL, last_login_at VARCHAR(40))""",
    """CREATE TABLE sessions(token_hash VARCHAR(64) PRIMARY KEY, user_id INTEGER NOT NULL,
    created_at VARCHAR(40), last_seen VARCHAR(40), ip MEDIUMTEXT, user_agent MEDIUMTEXT,
    FOREIGN KEY(user_id) REFERENCES users(id), INDEX sessions_user(user_id))""",
    """CREATE TABLE batches(id INTEGER PRIMARY KEY AUTO_INCREMENT, user_id INTEGER NOT NULL,
    status VARCHAR(16) NOT NULL CHECK(status IN('open','closed')), created_at VARCHAR(40), closed_at VARCHAR(40),
    open_user_id INTEGER GENERATED ALWAYS AS (IF(status='open',user_id,NULL)) STORED,
    UNIQUE KEY batches_one_open(open_user_id), FOREIGN KEY(user_id) REFERENCES users(id))""",
    """CREATE TABLE documents(id INTEGER PRIMARY KEY AUTO_INCREMENT, batch_id INTEGER NOT NULL,
    user_id INTEGER NOT NULL, name MEDIUMTEXT NOT NULL, category MEDIUMTEXT NOT NULL DEFAULT ('未分类'),
    page_count INTEGER NOT NULL, review_status VARCHAR(16) NOT NULL DEFAULT 'pending'
    CHECK(review_status IN('pending','reviewed')), reviewed_at VARCHAR(40),
    fields_json MEDIUMTEXT NOT NULL DEFAULT ('[]'), checklist_json MEDIUMTEXT NOT NULL DEFAULT ('[]'),
    export_count INTEGER NOT NULL DEFAULT 0, version INTEGER NOT NULL DEFAULT 1,
    created_at VARCHAR(40), updated_at VARCHAR(40), deleted_at VARCHAR(40),
    FOREIGN KEY(batch_id) REFERENCES batches(id), FOREIGN KEY(user_id) REFERENCES users(id),
    INDEX documents_owner(user_id,created_at))""",
    """CREATE TABLE pages(id INTEGER PRIMARY KEY AUTO_INCREMENT, document_id INTEGER NOT NULL,
    page_no INTEGER NOT NULL, image_path MEDIUMTEXT, image_mime MEDIUMTEXT, image_bytes INTEGER,
    image_sha256 MEDIUMTEXT, image_purged_at VARCHAR(40), status VARCHAR(16) NOT NULL CHECK(status IN
    ('waiting','queued','recognizing','done','empty','truncated','failed','cancelled')),
    model_text MEDIUMTEXT, text MEDIUMTEXT, finish_reason MEDIUMTEXT, latency_ms INTEGER,
    error_code MEDIUMTEXT, error_message MEDIUMTEXT, attempts INTEGER NOT NULL DEFAULT 0,
    version INTEGER NOT NULL DEFAULT 1, updated_at VARCHAR(40), model_label MEDIUMTEXT,
    UNIQUE(document_id,page_no), FOREIGN KEY(document_id) REFERENCES documents(id), INDEX pages_status(status))""",
    """CREATE TABLE audit_log(id INTEGER PRIMARY KEY AUTO_INCREMENT, time VARCHAR(40) NOT NULL, user_id INTEGER,
    username VARCHAR(255), ip MEDIUMTEXT, action VARCHAR(100) NOT NULL, batch_id INTEGER, document_id INTEGER,
    page_no INTEGER, detail_json MEDIUMTEXT NOT NULL DEFAULT ('{}'), INDEX audit_time(time))""",
    'CREATE TABLE settings(`key` VARCHAR(255) PRIMARY KEY, value MEDIUMTEXT NOT NULL)',
    """CREATE TABLE favorites(user_id INTEGER NOT NULL, document_id INTEGER NOT NULL, created_at VARCHAR(40),
    PRIMARY KEY(user_id,document_id), FOREIGN KEY(user_id) REFERENCES users(id),
    FOREIGN KEY(document_id) REFERENCES documents(id))""",
    """CREATE TABLE model_profiles(id INTEGER PRIMARY KEY AUTO_INCREMENT, name VARCHAR(255) UNIQUE NOT NULL,
    protocol VARCHAR(16) NOT NULL CHECK(protocol IN('openai','anthropic','paddlex_layout')), base_url MEDIUMTEXT NOT NULL,
    api_key MEDIUMTEXT NOT NULL DEFAULT (''), model MEDIUMTEXT NOT NULL, prompt MEDIUMTEXT NOT NULL,
    max_tokens INTEGER NOT NULL, temperature DOUBLE, extra_headers_json MEDIUMTEXT NOT NULL DEFAULT ('{}'),
    extra_body_json MEDIUMTEXT NOT NULL DEFAULT ('{}'), timeout_seconds INTEGER NULL, max_concurrency INTEGER NULL,
    created_at VARCHAR(40), updated_at VARCHAR(40))""",
]
SQLITE_CATEGORIES = """CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL,
    description TEXT NOT NULL DEFAULT '', model_id INTEGER, prompt TEXT NOT NULL DEFAULT '',
    enabled INTEGER NOT NULL DEFAULT 1, sort INTEGER NOT NULL DEFAULT 0, created_at TEXT, updated_at TEXT)"""
MYSQL_CATEGORIES = """CREATE TABLE IF NOT EXISTS categories(id INTEGER PRIMARY KEY AUTO_INCREMENT,
    name VARCHAR(255) UNIQUE NOT NULL, description MEDIUMTEXT NOT NULL, model_id INTEGER NULL,
    prompt MEDIUMTEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1, sort INTEGER NOT NULL DEFAULT 0,
    created_at VARCHAR(40), updated_at VARCHAR(40)) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci"""
MYSQL_SCHEMA = [sql + ' ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci'
                for sql in MYSQL_SCHEMA]

SCHEMA_VERSION = 14
CLASSIFY_COLUMNS = (('category_source', 'VARCHAR(16)'), ('category_status', 'VARCHAR(16)'),
                    ('classify_result', 'TEXT'), ('classify_ms', 'INTEGER'), ('user_note', 'TEXT'))


class Database:
    @classmethod
    def from_config(cls, config):
        return cls(config.data_dir, MysqlDialect(config) if getattr(config, 'db_backend', 'sqlite') == 'mysql'
                   else SqliteDialect())

    def __init__(self, data_dir, dialect=None):
        self.data_dir = Path(data_dir).resolve()
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.path = self.data_dir / 'ocr.db'
        self.lock = threading.RLock()
        self._depth = 0
        self._closed = False
        self.dialect = dialect or SqliteDialect()
        self.backend = self.dialect.backend
        self.conn = self.dialect.connect(self.path)
        try:
            self.migrate()
        except BaseException:
            self.conn.close()
            self._closed = True
            raise

    def migrate(self):
        if self.backend == 'mysql':
            self.execute('CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL) ENGINE=InnoDB')
            row = self.one('SELECT MAX(version) AS version FROM schema_version')
            version = row['version'] or 0
            if version > SCHEMA_VERSION:
                raise ValueError('数据库版本高于当前程序支持的版本')
            if version == 0:
                for statement in MYSQL_SCHEMA:
                    self.execute(statement)
                self.execute('INSERT INTO schema_version VALUES(3)')
                version = 3
            elif not 3 <= version <= SCHEMA_VERSION:
                raise ValueError('Unsupported MySQL schema version')
            if version < 4:
                # MySQL DDL commits implicitly: tolerate a restart after ADD COLUMN.
                if not self.one("SHOW COLUMNS FROM pages LIKE 'regions'"):
                    self.execute('ALTER TABLE pages ADD COLUMN regions TEXT NULL')
                self.execute('UPDATE schema_version SET version=4')
            if version < 5:
                self.execute(MYSQL_CATEGORIES)
                self.execute('UPDATE schema_version SET version=5')
            if version < 6:
                self._migrate_classification()
            if version < 7:
                self._migrate_api_clients()
            if version < 8:
                self._migrate_pdf()
            if version < 9:
                self._migrate_model_profiles()
            if version < 10:
                self._migrate_layout()
            if version < 11:
                self._migrate_strategy()
            if version < 12:
                self._migrate_model_override()
            if version < 13:
                self._migrate_crosscheck()
            if version < 14:
                self._migrate_file_hash()
            return
        with self.transaction():
            self.conn.execute('CREATE TABLE IF NOT EXISTS schema_version(version INTEGER NOT NULL)')
            row = self.conn.execute('SELECT MAX(version) FROM schema_version').fetchone()
            version = row[0] or 0
            if version > SCHEMA_VERSION:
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
                    protocol TEXT NOT NULL CHECK(protocol IN('openai','anthropic','paddlex_layout')),
                    base_url TEXT NOT NULL, api_key TEXT NOT NULL DEFAULT '', model TEXT NOT NULL,
                    prompt TEXT NOT NULL, max_tokens INTEGER NOT NULL, temperature REAL,
                    extra_headers_json TEXT NOT NULL DEFAULT '{}',
                    extra_body_json TEXT NOT NULL DEFAULT '{}', timeout_seconds INTEGER NULL,
                    max_concurrency INTEGER NULL, created_at TEXT, updated_at TEXT)""")
                self.conn.execute('ALTER TABLE pages ADD COLUMN model_label TEXT')
                self.conn.execute('UPDATE schema_version SET version=3')
            if version < 4:
                self.execute('ALTER TABLE pages ADD COLUMN regions TEXT')
                self.execute('UPDATE schema_version SET version=4')
            if version < 5:
                self.execute(SQLITE_CATEGORIES)
                self.execute('UPDATE schema_version SET version=5')
            if version < 6:
                self._migrate_classification()
            if version < 7:
                self._migrate_api_clients()
            if version < 8:
                self._migrate_pdf()
            if version < 9:
                self._migrate_model_profiles()
            if version < 10:
                self._migrate_layout()
            if version < 11:
                self._migrate_strategy()
            if version < 12:
                self._migrate_model_override()
            if version < 13:
                self._migrate_crosscheck()
            if version < 14:
                self._migrate_file_hash()

    def _columns(self, table):
        if self.backend == 'mysql':
            return {row['Field'] for row in self.query('SHOW COLUMNS FROM ' + table)}
        return {row['name'] for row in self.query('PRAGMA table_info(' + table + ')')}

    def _migrate_file_hash(self):
        """契约修订 46：原文件的 SHA-256，用于重复上传提醒。以前的材料没有，留空。"""
        if 'file_sha256' not in self._columns('documents'):
            self.execute('ALTER TABLE documents ADD COLUMN file_sha256 VARCHAR(64) NULL')
        if self.backend != 'mysql':
            self.execute('CREATE INDEX IF NOT EXISTS documents_file ON documents(user_id,file_sha256)')
        elif not self.one("SHOW INDEX FROM documents WHERE Key_name='documents_file'"):      # MySQL 没有 IF NOT EXISTS
            self.execute('CREATE INDEX documents_file ON documents(user_id,file_sha256)')
        self.execute('UPDATE schema_version SET version=14')

    def _migrate_crosscheck(self):
        for table, name, kind in (('categories', 'compare_model_id', 'INTEGER'),
                                  ('pages', 'compare_text', 'MEDIUMTEXT'),
                                  ('pages', 'compare_label', 'TEXT')):
            if name not in self._columns(table):
                self.execute('ALTER TABLE {} ADD COLUMN {} {} NULL'.format(table, name, kind))
        self.execute('UPDATE schema_version SET version=13')

    def _migrate_model_override(self):
        """2026-12-10：管理员上传时指定的识别模型，优先于类别配置（经办人仍按类别）。"""
        if 'model_override' not in self._columns('documents'):
            self.execute('ALTER TABLE documents ADD COLUMN model_override INTEGER NULL')
        self.execute('UPDATE schema_version SET version=12')

    def _migrate_strategy(self):
        """契约修订 24：类别编码、类别级版面分析服务、材料提交时固定的识别策略。"""
        for table, name, definition in (('categories', 'code', 'VARCHAR(32) NULL'),
                                        ('categories', 'layout_model_id', 'INTEGER NULL'),
                                        ('documents', 'strategy', 'TEXT NULL')):
            if name not in self._columns(table):
                self.execute('ALTER TABLE {} ADD COLUMN {} {}'.format(table, name, definition))
        if self.backend == 'mysql':
            if not self.one("SHOW INDEX FROM categories WHERE Key_name='categories_code'"):
                self.execute('CREATE UNIQUE INDEX categories_code ON categories(code)')
        else:
            self.execute('CREATE UNIQUE INDEX IF NOT EXISTS categories_code ON categories(code)')
        self.execute('UPDATE schema_version SET version=11')

    def _migrate_layout(self):
        """契约修订 23：复杂版面模式。类别默认值、材料本次模式，以及版面分析服务协议。"""
        for table, name, definition in (('categories', 'layout_mode', 'INTEGER NOT NULL DEFAULT 0'),
                                        ('documents', 'layout_mode', 'INTEGER NULL'),
                                        ('documents', 'layout_source', 'VARCHAR(16) NULL')):
            if name not in self._columns(table):
                self.execute('ALTER TABLE {} ADD COLUMN {} {}'.format(table, name, definition))
        allowed = "CHECK(protocol IN('openai','anthropic','paddlex_layout'))"
        if self.backend == 'mysql':
            # MySQL DDL 会隐式提交：先删旧检查约束再加新约束，重启后可重复执行。
            for row in self.query("SELECT CONSTRAINT_NAME AS name FROM information_schema.TABLE_CONSTRAINTS "
                                  "WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME='model_profiles' "
                                  "AND CONSTRAINT_TYPE='CHECK'"):
                self.execute('ALTER TABLE model_profiles DROP CHECK `' + row['name'] + '`')
            self.execute('ALTER TABLE model_profiles ADD CONSTRAINT model_profiles_protocol ' + allowed)
        else:
            sql = self.one("SELECT sql FROM sqlite_master WHERE type='table' AND name='model_profiles'")['sql']
            if 'paddlex_layout' not in sql:
                # SQLite 不能修改检查约束，按原定义重建表并保留全部数据和 id。
                columns = ','.join(row['name'] for row in self.query('PRAGMA table_info(model_profiles)'))
                rebuilt = sql.replace("CHECK(protocol IN('openai','anthropic'))", allowed, 1)
                rebuilt = rebuilt.replace('model_profiles', 'model_profiles_v10', 1)
                self.execute(rebuilt)
                self.execute('INSERT INTO model_profiles_v10({0}) SELECT {0} FROM model_profiles'.format(columns))
                self.execute('DROP TABLE model_profiles')
                self.execute('ALTER TABLE model_profiles_v10 RENAME TO model_profiles')
        self.execute('UPDATE schema_version SET version=10')

    def _migrate_model_profiles(self):
        mysql = self.backend == 'mysql'
        columns = ({row['Field'] for row in self.query('SHOW COLUMNS FROM model_profiles')}
                   if mysql else {row['name'] for row in self.query('PRAGMA table_info(model_profiles)')})
        for name in ('timeout_seconds', 'max_concurrency'):
            if name not in columns:
                self.execute('ALTER TABLE model_profiles ADD COLUMN ' + name + ' INTEGER NULL')
        self.execute('UPDATE schema_version SET version=9')

    def _migrate_pdf(self):
        mysql = self.backend == 'mysql'
        columns = ({row['Field'] for row in self.query('SHOW COLUMNS FROM documents')} if mysql else {row['name'] for row in self.query('PRAGMA table_info(documents)')})
        for name, definition in (('split_status', 'VARCHAR(20)'), ('split_done', 'INTEGER NOT NULL DEFAULT 0'), ('pdf_path', 'TEXT'), ('split_error', 'TEXT')):
            if name not in columns:
                self.execute('ALTER TABLE documents ADD COLUMN {} {}'.format(name, definition))
        self.execute('UPDATE schema_version SET version=8')

    def _migrate_api_clients(self):
        mysql = self.backend == 'mysql'
        id_type = 'INTEGER PRIMARY KEY' + (' AUTO_INCREMENT' if mysql else '')
        options = ' ENGINE=InnoDB DEFAULT CHARSET=utf8mb4' if mysql else ''
        self.execute("""CREATE TABLE IF NOT EXISTS api_clients(
            id {}, name VARCHAR(50) NOT NULL UNIQUE, key_id VARCHAR(8) NOT NULL UNIQUE,
            key_hash VARCHAR(64) NOT NULL, prev_key_hash VARCHAR(64), prev_key_expires_at VARCHAR(40),
            user_id INTEGER NOT NULL UNIQUE, allowed_ips TEXT NOT NULL, rate_per_minute INTEGER NOT NULL DEFAULT 60,
            daily_pages INTEGER NOT NULL DEFAULT 2000, max_inflight_pages INTEGER NOT NULL DEFAULT 0,
            expires_at VARCHAR(40), enabled INTEGER NOT NULL DEFAULT 1, note TEXT NOT NULL,
            created_at VARCHAR(40) NOT NULL, updated_at VARCHAR(40) NOT NULL, last_used_at VARCHAR(40),
            FOREIGN KEY(user_id) REFERENCES users(id)){}""".format(id_type, options))
        self.execute("""CREATE TABLE IF NOT EXISTS api_usage(
            client_id INTEGER NOT NULL, day VARCHAR(10) NOT NULL, requests INTEGER NOT NULL DEFAULT 0,
            pages INTEGER NOT NULL DEFAULT 0, failures INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(client_id,day),
            FOREIGN KEY(client_id) REFERENCES api_clients(id)){}""".format(options))
        for table, column, definition in (
                ('users', 'kind', "VARCHAR(10) NOT NULL DEFAULT 'person'"),
                ('documents', 'api_client_id', 'INTEGER'),
                ('documents', 'external_id', 'VARCHAR(100)' + (' COLLATE utf8mb4_bin' if mysql else ''))):
            exists = (self.one('SHOW COLUMNS FROM ' + table + ' LIKE ?', (column,)) if mysql
                      else any(row['name'] == column for row in self.query('PRAGMA table_info(' + table + ')')))
            if not exists:
                self.execute('ALTER TABLE {} ADD COLUMN {} {}'.format(table, column, definition))
        if not mysql or not self.one("SHOW INDEX FROM documents WHERE Key_name='ix_document_external'"):
            self.execute('CREATE UNIQUE INDEX ' + ('' if mysql else 'IF NOT EXISTS ') +
                         'ix_document_external ON documents(api_client_id,external_id)')
        self.execute('UPDATE schema_version SET version=7')

    def _migrate_classification(self):
        # MySQL commits each ALTER separately. A restart must resume at the first missing column.
        if self.backend == 'mysql':
            columns = {row['Field'] for row in self.query('SHOW COLUMNS FROM documents')}
            id_type = 'INTEGER PRIMARY KEY AUTO_INCREMENT'
            table_options = ' ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci'
        else:
            columns = {row['name'] for row in self.query('PRAGMA table_info(documents)')}
            id_type, table_options = 'INTEGER PRIMARY KEY', ''
        for name, sql_type in CLASSIFY_COLUMNS:
            if name not in columns:
                self.execute('ALTER TABLE documents ADD COLUMN ' + name + ' ' + sql_type)
        self.execute("""CREATE TABLE IF NOT EXISTS category_feedback(
            id {}, document_id INTEGER NOT NULL, candidates TEXT, question TEXT, answer TEXT,
            final TEXT, created_at VARCHAR(40), FOREIGN KEY(document_id) REFERENCES documents(id)
            ON DELETE CASCADE){}""".format(id_type, table_options))
        self.execute('UPDATE schema_version SET version=6')

    @contextmanager
    def transaction(self):
        with self.lock:
            outer = self._depth == 0
            if outer:
                self.execute('START TRANSACTION' if self.backend == 'mysql' else 'BEGIN IMMEDIATE')
            else:
                self.execute('SAVEPOINT nested_{}'.format(self._depth))
            depth = self._depth
            self._depth += 1
            try:
                yield self
            except BaseException:
                if outer:
                    self.execute('ROLLBACK')
                else:
                    self.execute('ROLLBACK TO SAVEPOINT nested_{}'.format(depth))
                    self.execute('RELEASE SAVEPOINT nested_{}'.format(depth))
                raise
            else:
                if outer:
                    self.execute('COMMIT')
                else:
                    self.execute('RELEASE SAVEPOINT nested_{}'.format(depth))
            finally:
                self._depth -= 1

    def execute(self, sql, args=()):
        with self.lock:
            if self.backend == 'sqlite':
                return self.dialect.execute(self.conn, sql, args)
            for attempt in range(2):
                try:
                    if self._closed:
                        raise OperationalError('Database is closed')
                    if not self._depth:
                        self.conn.ping(reconnect=True)
                    return Result(self.dialect.execute(self.conn, sql, args))
                except self.dialect.driver.Error as exc:
                    code = exc.args[0] if exc.args and isinstance(exc.args[0], int) else 0
                    if not self._depth and not attempt and code in (0, 2006, 2013):
                        continue
                    kind = (IntegrityError if isinstance(exc, self.dialect.driver.IntegrityError)
                            or code in (3819, 4025) else OperationalError)
                    raise kind(code, 'MySQL operation failed') from None

    def query(self, sql, args=()):
        with self.lock:
            return [dict(row) for row in self.execute(sql, args).fetchall()]

    def one(self, sql, args=()):
        with self.lock:
            row = self.execute(sql, args).fetchone()
            return dict(row) if row is not None else None

    def insert_ignore(self, table, cols, values):
        # MySQL INSERT IGNORE also suppresses invalid data and FK errors; a
        # no-op duplicate update suppresses duplicate keys only.
        # 部署脚本只要求 SQLite ≥3.8，ON CONFLICT 需 3.24；老版本退回 OR IGNORE（也会忽略 CHECK 冲突）。
        quoted = [identifier(col) for col in cols]
        legacy = self.backend == 'sqlite' and sqlite3.sqlite_version_info < (3, 24)
        head = 'INSERT OR IGNORE INTO' if legacy else 'INSERT INTO'
        sql = '{} {}({}) VALUES({})'.format(head, identifier(table), ','.join(quoted), ','.join('?' for _ in cols))
        if self.backend == 'mysql':
            sql += ' ON DUPLICATE KEY UPDATE {0}={0}'.format(quoted[0])
        elif not legacy:
            sql += ' ON CONFLICT DO NOTHING'
        return self.execute(sql, values)

    def upsert(self, table, cols, values, key_cols):
        quoted = [identifier(col) for col in cols]
        updates = [identifier(col) for col in cols if col not in key_cols]
        if not updates:
            return self.insert_ignore(table, cols, values)
        # SQLite 的 OR REPLACE 会整行替换，调用方须给出全部列（现有调用只有 settings 两列）。
        head = 'INSERT INTO' if self.backend == 'mysql' else 'INSERT OR REPLACE INTO'
        sql = '{} {}({}) VALUES({})'.format(head, identifier(table), ','.join(quoted), ','.join('?' for _ in cols))
        if self.backend == 'mysql':
            sql += ' ON DUPLICATE KEY UPDATE ' + ','.join(c + '=VALUES(' + c + ')' for c in updates)
        return self.execute(sql, values)

    def bump_settings_revision(self):
        self.insert_ignore('settings', ['key', 'value'], ['_rev', '0'])
        self.execute("UPDATE settings SET value=CAST(value AS " +
                     ('UNSIGNED' if self.backend == 'mysql' else 'INTEGER') + ")+1 WHERE `key`='_rev'")

    def size_bytes(self):
        # MySQL storage lives at the database service, not in the application directory.
        return self.path.stat().st_size if self.backend == 'sqlite' else 0

    def close(self):
        with self.lock:
            if not self._closed:
                self.conn.close()
                self._closed = True
