"""Backend-neutral storage behavior and MySQL adapter edge cases."""
from dbfixture import database, configure, sqlite_only, MYSQL
from contextlib import closing
import tempfile
import unittest
from unittest.mock import patch
import json

from server import db as storage
from server.config import load_config


class DialectTest(unittest.TestCase):
    def test_placeholder_literals_and_percent(self):
        self.assertEqual(storage.mysql_sql("SELECT ?, '?', 'a''?%', `key` FROM settings WHERE value LIKE '%?%'"),
                         "SELECT %s, '?', 'a''?%%', `key` FROM settings WHERE value LIKE '%%?%%'")

    def test_config_validation_and_environment(self):
        config = load_config(environ={'OCR_DB_BACKEND': 'mysql', 'OCR_MYSQL_USER': 'test',
                                     'OCR_MYSQL_DATABASE': 'test', 'OCR_MYSQL_PASSWORD': 'fiction'})
        self.assertEqual(config.db_backend, 'mysql')
        self.assertTrue(config.mysql_ssl)
        self.assertEqual(config.mysql_password, 'fiction')
        for env in ({'OCR_DB_BACKEND': 'bad'}, {'OCR_DB_BACKEND': 'mysql'},
                    {'OCR_MYSQL_PORT': '65536'}):
            with self.assertRaises(ValueError):
                load_config(environ=env)

    def test_helpers_constraints_and_revision(self):
        with tempfile.TemporaryDirectory() as folder, closing(database(self, folder)) as db:
            db.insert_ignore('settings', ['key', 'value'], ['test', 'a'])
            db.insert_ignore('settings', ['key', 'value'], ['test', 'b'])
            self.assertEqual(db.one('SELECT value FROM settings WHERE `key`=?', ('test',))['value'], 'a')
            db.upsert('settings', ['key', 'value'], ['test', 'b'], ['key'])
            self.assertEqual(db.one('SELECT value FROM settings WHERE `key`=?', ('test',))['value'], 'b')
            with self.assertRaises(storage.IntegrityError):
                db.execute('INSERT INTO settings(`key`,value) VALUES(?,?)', ('test', 'c'))
            self.assertTrue(storage.is_busy(storage.OperationalError(1213, 'deadlock')))
            self.assertFalse(storage.is_busy(storage.OperationalError(2003, 'connection')))

    def test_cursor_result_and_key_only_upsert(self):
        with tempfile.TemporaryDirectory() as folder, closing(database(self, folder)) as db:
            db.upsert('settings', ['key', 'value'], ['cursor', 'value'], ['key'])
            db.execute('CREATE TABLE fixture_keys(id INTEGER PRIMARY KEY)')
            db.upsert('fixture_keys', ['id'], [1], ['id'])
            db.upsert('fixture_keys', ['id'], [1], ['id'])
            self.assertEqual(db.one('SELECT COUNT(*) AS n FROM fixture_keys')['n'], 1)
            cursor = db.execute("SELECT `key`,value FROM settings WHERE `key`='cursor'")
            self.assertEqual(dict(cursor.fetchone()), {'key': 'cursor', 'value': 'value'})
            self.assertIsNone(cursor.fetchone())
            self.assertEqual(cursor.fetchall(), [])
            cursor = db.execute("UPDATE settings SET value='changed' WHERE `key`='cursor'")
            self.assertEqual(cursor.rowcount, 1)

    def test_connection_errors_are_sanitized_and_tls_is_configurable(self):
        import ssl
        config = load_config(environ={'OCR_DB_BACKEND': 'mysql', 'OCR_MYSQL_USER': 'fiction',
                                     'OCR_MYSQL_DATABASE': 'fiction', 'OCR_MYSQL_PASSWORD': 'fiction-secret'})
        dialect = storage.MysqlDialect(config)
        self.assertEqual(dialect.options['ssl'].verify_mode, ssl.CERT_NONE)
        self.assertEqual(dialect.options['charset'], 'utf8mb4')
        self.assertTrue(dialect.options['autocommit'])
        with patch.object(dialect.driver, 'connect', side_effect=ValueError('fiction-secret')):
            with self.assertRaises(storage.OperationalError) as caught:
                dialect.connect(None)
        self.assertNotIn('fiction-secret', str(caught.exception))
        self.assertTrue(caught.exception.__suppress_context__)
        config.mysql_ssl = False
        self.assertTrue(storage.MysqlDialect(config).options['ssl_disabled'])

    def test_placeholder_escapes_and_comments(self):
        self.assertEqual(storage.mysql_sql("SELECT 'a\\\'?%', \"?%\", ? -- ?%\n/* ?% */"),
                         "SELECT 'a\\\'?%%', \"?%%\", %s -- ?%%\n/* ?%% */")

    def test_open_batch_foreign_key_check_and_unicode(self):
        with tempfile.TemporaryDirectory() as folder, closing(database(self, folder)) as db:
            user = db.execute("INSERT INTO users(username,display_name,role,password_hash,created_at) "
                              "VALUES('fiction','𠮷','operator','unused',?)", (storage.now(),)).lastrowid
            db.execute("INSERT INTO batches(user_id,status) VALUES(?,'open')", (user,))
            with self.assertRaises(storage.IntegrityError):
                db.execute("INSERT INTO batches(user_id,status) VALUES(?,'open')", (user,))
            db.execute("INSERT INTO batches(user_id,status) VALUES(?,'closed')", (user,))
            db.execute("UPDATE batches SET status='closed'")
            db.execute("INSERT INTO batches(user_id,status) VALUES(?,'open')", (user,))
            with self.assertRaises(storage.IntegrityError):
                db.insert_ignore('batches', ['user_id', 'status'], [user + 1000, 'open'])
            with self.assertRaises(storage.IntegrityError):
                db.insert_ignore('batches', ['user_id', 'status'], [user, 'invalid'])
            self.assertEqual(db.one('SELECT display_name FROM users')['display_name'], '𠮷')

    @sqlite_only
    def test_legacy_sqlite_without_on_conflict(self):
        # 部署脚本接受 SQLite ≥3.8；<3.24 时 insert_ignore/upsert 须改用 OR IGNORE/OR REPLACE。
        with tempfile.TemporaryDirectory() as folder, closing(database(self, folder)) as db, \
                patch.object(storage.sqlite3, 'sqlite_version_info', (3, 8, 0)), \
                patch.object(db, 'execute', wraps=db.execute) as spy:
            db.insert_ignore('settings', ['key', 'value'], ['k', 'a'])
            db.insert_ignore('settings', ['key', 'value'], ['k', 'b'])
            db.upsert('settings', ['key', 'value'], ['k', 'c'], ['key'])
            self.assertEqual(db.one("SELECT value FROM settings WHERE `key`='k'")['value'], 'c')
            self.assertFalse(any('ON CONFLICT' in call.args[0] for call in spy.call_args_list))

    def test_revision_across_connections_and_rollback(self):
        from server.runtime_settings import RuntimeSettings
        from server.model_profiles import ModelProfiles
        with tempfile.TemporaryDirectory() as folder, closing(database(self, folder)) as db, \
                closing(database(self, folder)) as other:
            config = load_config(environ={})
            settings = RuntimeSettings(db, config)
            writer = RuntimeSettings(other, config)
            self.assertEqual(settings.max_tokens, 4096)
            writer.update({'max_tokens': 8192})
            self.assertEqual(settings.max_tokens, 8192)
            rev = int(db.one("SELECT value FROM settings WHERE `key`='_rev'")['value'])
            ModelProfiles(writer).activate(0)
            self.assertEqual(int(db.one("SELECT value FROM settings WHERE `key`='_rev'")['value']), rev + 1)
            with self.assertRaises(RuntimeError):
                with other.transaction():
                    writer.update({'max_tokens': 2048})
                    raise RuntimeError('rollback')
            self.assertEqual(settings.max_tokens, 8192)

    def test_health_and_settings_never_publish_db_password(self):
        from server.api import Application
        with tempfile.TemporaryDirectory() as folder:
            config = load_config(environ={})
            config.data_dir, config.mock = folder, True
            configure(self, config)
            # Preserve real test credentials; the canary belongs only to SQLite config.
            if not MYSQL:
                config.mysql_password = 'fictional-db-password'
            with patch('server.api.QueueWorker.start'), patch('server.api.Retention.start'):
                app = Application(config)
            try:
                health = app.dispatch('GET', '/api/health', {}, b'', '', '', '', '')[0]
                self.assertEqual(health['db'], 'mysql' if MYSQL else 'sqlite')
                self.assertNotIn('mysql_password', json.dumps(health))
                self.assertNotIn(config.mysql_password, json.dumps(health) + json.dumps(app.config.items()))
                stats = app.admin.dispatch('GET', ['stats'], {}, {}, {'role': 'admin'}, '')
                self.assertGreaterEqual(stats['disk']['db_bytes'], 0)
                if MYSQL:
                    self.assertFalse((app.db.data_dir / 'ocr.db').exists())
            finally:
                app.close()

    @unittest.skipUnless(MYSQL, 'MySQL connection recovery')
    def test_disconnect_reconnect_and_transaction_does_not_retry(self):
        with tempfile.TemporaryDirectory() as folder, closing(database(self, folder)) as db:
            db.conn.close()
            self.assertEqual(db.one('SELECT 7 AS n')['n'], 7)
            with patch.object(db.conn, 'ping', wraps=db.conn.ping) as ping:
                with self.assertRaises(storage.OperationalError):
                    with db.transaction():
                        db.conn.close()
                        db.one('SELECT 1 AS n')
                # Only START TRANSACTION may ping; transaction SQL must not reconnect.
                self.assertEqual(ping.call_count, 1)
            self.assertEqual(db.one('SELECT 8 AS n')['n'], 8)
