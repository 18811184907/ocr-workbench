from dbfixture import database, configure, sqlite_only, MYSQL
import hashlib
import json
import re
import tempfile
import threading
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace


class FoundationTest(unittest.TestCase):
    def setUp(self):
        from server.db import Database
        from server.security import Security
        self.temp = tempfile.TemporaryDirectory()
        self.db = database(self, self.temp.name)
        self.security = Security(self.db, SimpleNamespace(session_idle_minutes=30))

    def tearDown(self):
        self.db.close()
        self.temp.cleanup()

    def test_migrations_and_concurrent_writes(self):
        self.db.migrate()
        self.db.migrate()
        self.assertEqual(self.db.one('SELECT COUNT(*) AS n FROM schema_version')['n'], 1)
        if not MYSQL:
            self.assertEqual(self.db.one('PRAGMA journal_mode')['journal_mode'], 'wal')
        errors = []
        def write(i):
            try:
                for j in range(20):
                    with self.db.transaction():
                        self.db.execute('INSERT INTO settings(`key`,value) VALUES (?,?)',
                                        ('test-{}-{}'.format(i, j), '1'))
            except Exception as exc:
                errors.append(exc)
        threads = [threading.Thread(target=write, args=(i,)) for i in range(4)]
        for thread in threads: thread.start()
        for thread in threads: thread.join()
        self.assertFalse(errors)
        self.assertEqual(self.db.one("SELECT COUNT(*) AS n FROM settings WHERE `key` LIKE 'test-%'")['n'], 80)

    def test_password_policy_hash_lock_reset(self):
        from server.security import hash_password, verify_password, validate_password
        from server.ocr_client import ServiceError
        encoded = hash_password('Example123')
        self.assertRegex(encoded, r'^pbkdf2_sha256\$200000\$[0-9a-f]{32}\$[0-9a-f]{64}$')
        self.assertTrue(verify_password('Example123', encoded))
        self.assertFalse(verify_password('wrong', encoded))
        self.assertFalse(verify_password('Example123', 'bad'))
        for name, password in [('a', 'short1'), ('a', 'abcdefgh'), ('a', '12345678'), ('Example123', 'Example123')]:
            with self.assertRaises(ServiceError): validate_password(name, password)
        user, password = self.security.create_user('operator', 'Operator', 'operator')
        self.assertEqual(len(password), 12)
        for _ in range(4):
            with self.assertRaises(ServiceError) as caught:
                self.security.login('operator', 'wrong')
            self.assertEqual(caught.exception.status, 401)
        with self.assertRaises(ServiceError) as caught:
            self.security.login('operator', 'wrong')
        self.assertEqual(caught.exception.status, 423)
        with self.assertRaises(ServiceError): self.security.login('operator', password)
        reset = self.security.reset_password(user['id'])
        token, logged = self.security.login('operator', reset)
        self.assertTrue(logged['must_change_password'])
        self.assertEqual(self.security.authenticate(token)['id'], user['id'])

    def test_session_last_seen_written_at_most_once_a_minute(self):
        self.security.create_user('touch', 'Touch', 'operator', 'Example123', False)
        token, _ = self.security.login('touch', 'Example123')
        recent = (datetime.now().astimezone() - timedelta(seconds=30)).isoformat()
        self.db.execute('UPDATE sessions SET last_seen=?', (recent,))
        self.security.authenticate(token)
        self.assertEqual(self.db.one('SELECT last_seen FROM sessions')['last_seen'], recent)
        stale = (datetime.now().astimezone() - timedelta(seconds=90)).isoformat()
        self.db.execute('UPDATE sessions SET last_seen=?', (stale,))
        self.security.authenticate(token)
        self.assertGreater(self.db.one('SELECT last_seen FROM sessions')['last_seen'], recent)

    def test_sessions_expiry_change_logout_and_admin(self):
        from server.ocr_client import ServiceError
        user, _ = self.security.create_user('admin', 'Admin', 'admin', 'Example123', False)
        token, _ = self.security.login('admin', 'Example123')
        other, _ = self.security.login('admin', 'Example123')
        self.assertNotIn(token, str(self.db.query('SELECT * FROM sessions')))
        self.security.change_password(user, token, 'Example123', 'Changed123')
        self.assertEqual(self.security.authenticate(token)['id'], user['id'])
        with self.assertRaises(ServiceError): self.security.authenticate(other)
        self.security.logout(token)
        with self.assertRaises(ServiceError): self.security.authenticate(token)
        token, _ = self.security.login('admin', 'Changed123')
        old = (datetime.now().astimezone() - timedelta(minutes=31)).isoformat()
        self.db.execute('UPDATE sessions SET last_seen=?', (old,))
        with self.assertRaises(ServiceError): self.security.authenticate(token)
        token, _ = self.security.login('admin', 'Changed123')
        old = (datetime.now().astimezone() - timedelta(hours=13)).isoformat()
        self.db.execute('UPDATE sessions SET created_at=?', (old,))
        with self.assertRaises(ServiceError): self.security.authenticate(token)
        for values in [{'disabled': True}, {'role': 'operator'}]:
            with self.assertRaises(ServiceError) as caught: self.security.update_user(user['id'], values)
            self.assertEqual(caught.exception.code, 'LAST_ADMIN')
        second, _ = self.security.create_user('admin2', 'Admin2', 'admin', 'Example123')
        token, _ = self.security.login('admin2', 'Example123')
        self.security.update_user(second['id'], {'disabled': True})
        with self.assertRaises(ServiceError): self.security.authenticate(token)

    def test_storage_magic_and_purge(self):
        from server.storage import Storage
        from server.retention import purge
        from server.db import now
        from server.ocr_client import ServiceError
        storage = Storage(self.temp.name)
        raw = b'\x89PNG\r\n\x1a\nexample'
        relative, digest = storage.save(raw, 'image/png')
        self.assertRegex(relative, r'^images/\d{4}/\d{2}/[a-f0-9]+\.png$')
        self.assertEqual(digest, hashlib.sha256(raw).hexdigest())
        self.assertEqual(storage.read(relative), raw)
        for content, mime in [(raw, 'image/jpeg'), (b'\x89PNG', 'image/png'), (raw, 'image/gif')]:
            with self.assertRaises(ServiceError): storage.save(content, mime)
        with self.assertRaises((ValueError, ServiceError)): storage.read('../escape')
        # Windows 多线程下 resolve() 偶尔带扩展前缀：仍应判为存储目录内。
        from unittest.mock import patch
        from server import storage as storage_module
        real = Path.resolve
        def prefixed(path, *args, **kwargs):
            value = real(path, *args, **kwargs)
            return Path(storage_module.EXTENDED + str(value)) if value.name.endswith('.png') else value
        with patch.object(Path, 'resolve', prefixed):
            self.assertEqual(storage.read(relative), raw)
        user, _ = self.security.create_user('tester', 'Tester', 'operator')
        batch = self.db.execute("INSERT INTO batches(user_id,status,created_at) VALUES (?,'open',?)", (user['id'], now())).lastrowid
        old = (datetime.now().astimezone() - timedelta(days=91)).isoformat()
        doc = self.db.execute('INSERT INTO documents(batch_id,user_id,name,page_count,created_at) VALUES (?,?,?,?,?)', (batch,user['id'],'sample',1,old)).lastrowid
        self.db.execute("INSERT INTO pages(document_id,page_no,image_path,status,text) VALUES (?,1,?,'done','keep')", (doc,relative))
        self.assertEqual(purge(self.db, storage), 1)
        row = self.db.one('SELECT * FROM pages')
        self.assertIsNone(row['image_path'])
        self.assertTrue(row['image_purged_at'])
        self.assertEqual(row['text'], 'keep')
        self.assertFalse((Path(self.temp.name) / relative).exists())
        self.assertEqual(len(self.db.query("SELECT * FROM audit_log WHERE action='image_purge'")), 1)
        relative, _ = storage.save(raw, 'image/png')
        deleted = (datetime.now().astimezone() - timedelta(days=8)).isoformat()
        self.db.execute('UPDATE documents SET created_at=?,deleted_at=?', (now(),deleted))
        self.db.execute('UPDATE pages SET image_path=?', (relative,))
        self.assertEqual(purge(self.db, storage), 1)

    def test_audit_append_only_source(self):
        for path in Path('server').glob('*.py'):
            text = path.read_text(encoding='utf-8')
            self.assertIsNone(re.search(r'\b(?:UPDATE\s+|DELETE\s+FROM\s+)audit_log\b', text, re.I), str(path))

    def test_account_audit_actor_and_secret_exclusion(self):
        actor, _ = self.security.create_user('admin', 'Admin', 'admin', 'Example123', False)
        target, secret = self.security.create_user('worker', 'Worker', 'operator', actor=actor, ip='192.0.2.4')
        self.security.update_user(target['id'], {'display_name': 'Worker Two'}, actor=actor, ip='192.0.2.4')
        reset = self.security.reset_password(target['id'], actor=actor, ip='192.0.2.4')
        token, user = self.security.login('worker', reset)
        self.security.change_password(user, token, reset, 'Changed123', ip='192.0.2.5')
        rows = self.db.query("SELECT * FROM audit_log WHERE action IN ('user_create','user_update','password_reset','password_change') ORDER BY id")
        for row in rows[1:4]:
            self.assertEqual(row['user_id'], actor['id'])
            self.assertEqual(row['ip'], '192.0.2.4')
        self.assertEqual(rows[-1]['user_id'], target['id'])
        self.assertEqual(rows[-1]['ip'], '192.0.2.5')
        for private in (secret, reset, token, 'Changed123', 'Example123', 'password_hash'):
            self.assertNotIn(private, str(rows))
            self.assertNotIn(private, str(user))

    def test_natural_unlock_and_disabled_login(self):
        from server.ocr_client import ServiceError
        user, _ = self.security.create_user('worker', 'Worker', 'operator', 'Example123')
        for _ in range(5):
            with self.assertRaises(ServiceError): self.security.login('worker', 'incorrect')
        past = (datetime.now().astimezone() - timedelta(seconds=1)).isoformat()
        self.db.execute('UPDATE users SET locked_until=? WHERE id=?', (past, user['id']))
        token, _ = self.security.login('worker', 'Example123')
        stored = self.db.one('SELECT * FROM users WHERE id=?', (user['id'],))
        self.assertEqual(stored['failed_count'], 0)
        self.assertIsNone(stored['locked_until'])
        self.security.update_user(user['id'], {'disabled': True})
        errors = []
        for name, password in [('worker', 'Example123'), ('absent', 'Example123')]:
            with self.assertRaises(ServiceError) as caught: self.security.login(name, password)
            errors.append((caught.exception.code, caught.exception.message, caught.exception.status))
        self.assertEqual(errors[0], errors[1])
        with self.assertRaises(ServiceError): self.security.authenticate(token)

    def test_purge_defers_active_images_and_counts_zero(self):
        from server.storage import Storage
        from server.retention import purge
        from server.db import now
        storage = Storage(self.temp.name)
        user, _ = self.security.create_user('worker', 'Worker', 'operator')
        batch = self.db.execute("INSERT INTO batches(user_id,status,created_at) VALUES (?,'open',?)", (user['id'],now())).lastrowid
        old = (datetime.now().astimezone() - timedelta(days=91)).isoformat()
        doc = self.db.execute('INSERT INTO documents(batch_id,user_id,name,page_count,created_at) VALUES (?,?,?,?,?)', (batch,user['id'],'sample',2,old)).lastrowid
        for number, status in enumerate(('queued', 'recognizing'), 1):
            relative, _ = storage.save(b'\x89PNG\r\n\x1a\nexample', 'image/png')
            self.db.execute('INSERT INTO pages(document_id,page_no,image_path,status) VALUES (?,?,?,?)', (doc,number,relative,status))
        self.assertEqual(purge(self.db, storage), 0)
        self.assertEqual(len(self.db.query("SELECT * FROM audit_log WHERE action='image_purge'")), 0)
        self.db.execute("UPDATE pages SET status='done'")
        self.assertEqual(purge(self.db, storage), 2)

    def test_close_waits_for_transaction_and_nested_rollback(self):
        import time
        from server.db import Database
        with self.db.transaction():
            self.db.execute("INSERT INTO settings(`key`,value) VALUES ('outer','yes')")
            try:
                with self.db.transaction():
                    self.db.execute("INSERT INTO settings(`key`,value) VALUES ('inner','no')")
                    raise ValueError('rollback')
            except ValueError:
                pass
        self.assertIsNotNone(self.db.one("SELECT * FROM settings WHERE `key`='outer'"))
        self.assertIsNone(self.db.one("SELECT * FROM settings WHERE `key`='inner'"))
        entered, release, closed = threading.Event(), threading.Event(), threading.Event()
        db = database(self, Path(self.temp.name) / 'close-test')
        errors = []
        def writer():
            try:
                with db.transaction():
                    entered.set()
                    release.wait(2)
                    db.execute("INSERT INTO settings(`key`,value) VALUES ('last','yes')")
            except Exception as exc:
                errors.append(exc)
        def closer():
            db.close()
            closed.set()
        first = threading.Thread(target=writer)
        second = threading.Thread(target=closer)
        first.start()
        self.assertTrue(entered.wait(1))
        second.start()
        self.assertFalse(closed.wait(.05))
        release.set()
        first.join(2)
        second.join(2)
        self.assertTrue(closed.is_set())
        self.assertFalse(errors)
        db.close()
        reopened = database(self, Path(self.temp.name) / 'close-test')
        self.assertEqual(reopened.one("SELECT * FROM settings WHERE `key`='last'")['value'], 'yes')
        reopened.close()
