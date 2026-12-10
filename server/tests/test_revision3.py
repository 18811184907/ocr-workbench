"""Regression checks for review revision 3; isolated data, no upstream."""
from dbfixture import database, configure, sqlite_only, MYSQL
import json
import sqlite3
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from server.api import Application
from server.config import load_config
from server.db import now
from server.ocr_client import ServiceError
from server.retention import purge

PNG = b'\x89PNG\r\n\x1a\nfictional'


class Revision3Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.config = load_config(environ={})
        self.config.data_dir, self.config.mock = self.temp.name, True
        self.app = Application(configure(self, self.config))
        self.addCleanup(self.temp.cleanup)
        self.addCleanup(self.app.close)
        self.user, _ = self.app.security.create_user('sample', 'Sample', 'operator', 'Example123', False)
        self.token, _ = self.app.security.login('sample', 'Example123')

    def call(self, method, path, data=None, token=None, raw=b''):
        return self.app.dispatch(method, '/api/' + path, data or {}, raw, 'image/png',
                                 token or self.token, '192.0.2.1', '')[0]

    def create(self, name='sample', count=1):
        return self.call('POST', 'documents', dict(name=name, page_count=count))['document']

    def test_health_reads_version(self):
        with patch('pathlib.Path.read_text', return_value='9.8.7\n'):
            self.assertEqual(self.call('GET', 'health')['version'], '9.8.7')

    def test_page_activity_keeps_material_version(self):
        doc = self.create()
        entered, release = threading.Event(), threading.Event()
        def blocked(*args):
            entered.set()
            release.wait(3)
            return 'recognized', 'stop', None
        with patch('server.queue_worker.recognize', side_effect=blocked):
            self.call('PUT', 'documents/{}/pages/1/image'.format(doc['id']), raw=PNG)
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(self.app.db.one('SELECT status FROM pages')['status'], 'recognizing')
                result = self.call('PUT', 'documents/{}'.format(doc['id']), dict(version=doc['version'], category='changed'))
                self.assertEqual(result['document']['category'], 'changed')
            finally:
                release.set()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            page = self.app.db.one('SELECT * FROM pages WHERE document_id=?', (doc['id'],))
            if page['status'] == 'done':
                break
            time.sleep(.01)
        self.assertEqual(page['status'], 'done')
        version = result['document']['version']
        self.assertEqual(self.app.db.one('SELECT version FROM documents')['version'], version)
        self.call('PUT', 'documents/{}/pages/1/text'.format(doc['id']), dict(version=page['version'], text='edited'))
        self.assertEqual(self.app.db.one('SELECT version FROM documents WHERE id=?', (doc['id'],))['version'], version)

    def test_review_warning_requires_ack_and_nonblank_text(self):
        doc = self.create()
        path = 'documents/{}/review'.format(doc['id'])
        for state in ('empty', 'truncated', 'failed', 'cancelled', 'waiting', 'queued', 'recognizing'):
            self.app.db.execute('UPDATE pages SET status=?,text=? WHERE document_id=?', (state, 'corrected', doc['id']))
            if state in ('empty', 'truncated'):
                for ack, text in ((False, 'corrected'), (True, '  ')):
                    self.app.db.execute('UPDATE pages SET text=?', (text,))
                    with self.assertRaises(ServiceError) as caught:
                        self.call('POST', path, dict(version=doc['version'], acknowledged_warnings=ack))
                    self.assertEqual(caught.exception.code, 'NOT_READY')
            else:
                with self.assertRaises(ServiceError):
                    self.call('POST', path, dict(version=doc['version'], acknowledged_warnings=True))
        for state in ('empty', 'truncated'):
            self.app.db.execute('UPDATE pages SET status=?,text=?', (state, 'corrected'))
            version = self.app.db.one('SELECT version FROM documents')['version']
            self.assertEqual(self.call('POST', path, dict(version=version, acknowledged_warnings=True))['document']['review_status'], 'reviewed')

    def test_fields_checklist_limits_and_audit(self):
        doc = self.create()
        path = 'documents/{}'.format(doc['id'])
        for value in ([{}] * 201, [{'key': 'x' * 65}], [{'label': 'x' * 65}], [{'value': 'x' * 2001}], ['bad']):
            with self.assertRaises(ServiceError):
                self.call('PUT', path, dict(version=doc['version'], fields=value))
        # 契约修订 5：清单为字符串数组；超 50 项、超长项、对象项均拒绝。
        for value in (['x'] * 51, ['x' * 65], [{}], [{'checked': True}]):
            with self.assertRaises(ServiceError):
                self.call('PUT', path, dict(version=doc['version'], checklist=value))
        accepted = self.call('PUT', path, dict(version=doc['version'], checklist=['户名', '账号']))
        doc = accepted.get('document', doc) if isinstance(accepted, dict) else doc
        result = self.call('PUT', path, dict(version=doc['version'], fields=[dict(name='n' * 100, value='ok', key='k' * 64)]))
        detail = json.loads(self.app.db.one("SELECT detail_json FROM audit_log WHERE action='fields_update' ORDER BY id DESC LIMIT 1")['detail_json'])
        self.assertLessEqual(len(detail['changes'][0]['name']), 64)
        self.assertEqual(len(result['document']['fields']), 1)

    def test_batch_quotas(self):
        self.config.max_documents_per_batch = 1
        self.create()
        with self.assertRaises(ServiceError) as caught:
            self.create()
        self.assertEqual((caught.exception.code, caught.exception.status), ('QUOTA_EXCEEDED', 413))
        self.config.max_documents_per_batch = 200
        self.config.max_pages_per_batch = 2
        self.create()
        with self.assertRaises(ServiceError):
            self.create()

    def test_disk_guard(self):
        doc = self.create()
        self.config.min_free_disk_mb = 10 ** 20
        with self.assertRaises(ServiceError) as caught:
            self.call('PUT', 'documents/{}/pages/1/image'.format(doc['id']), raw=PNG)
        self.assertEqual((caught.exception.code, caught.exception.status), ('DISK_FULL', 507))
        self.assertFalse(list((Path(self.temp.name) / 'images').rglob('*.png')))

    def test_history_sql_filter_escape_and_performance(self):
        doc = self.create('literal%_\\name')
        batch = doc['batch_id']
        with self.app.db.transaction():
            for index in range(999):
                cursor = self.app.db.execute('INSERT INTO documents(batch_id,user_id,name,page_count,created_at) VALUES(?,?,?,?,?)',
                                             (batch, self.user['id'], 'ordinary' + str(index), 1, now()))
                self.app.db.execute("INSERT INTO pages(document_id,page_no,status) VALUES(?,1,'done')", (cursor.lastrowid,))
        self.assertEqual(self.call('GET', 'documents?q=%25_\\')['total'], 1)
        started = time.perf_counter()
        with patch.object(self.app.documents, 'summary', wraps=self.app.documents.summary) as summary:
            result = self.call('GET', 'documents?recognition=done&page_size=20&page=2')
        self.assertLess(time.perf_counter() - started, .5)
        self.assertEqual(result['total'], 999)
        self.assertEqual(len(result['items']), 20)
        self.assertLessEqual(summary.call_count, 20)

    def test_admin_view_audit_per_session_document_ten_minutes(self):
        doc = self.create()
        path, _ = self.app.storage.save(PNG, 'image/png')
        self.app.db.execute('UPDATE pages SET image_path=?,image_mime=?', (path, 'image/png'))
        self.call('GET', 'documents/{}'.format(doc['id']))
        self.assertEqual(self.app.db.one("SELECT count(*) n FROM audit_log WHERE action='view_history_document'")['n'], 0)
        admin, _ = self.app.security.create_user('admin', 'Admin', 'admin', 'Example123', False)
        token, _ = self.app.security.login('admin', 'Example123')
        page = doc['pages'][0]['id']
        self.call('GET', 'pages/{}/image'.format(page), token=token)
        self.assertEqual(self.app.db.one("SELECT count(*) n FROM audit_log WHERE action='view_history_document'")['n'], 1)
        self.call('GET', 'documents/{}'.format(doc['id']), token=token)
        self.call('GET', 'documents/{}'.format(doc['id']), token=token)
        self.assertEqual(self.app.db.one("SELECT count(*) n FROM audit_log WHERE action='view_history_document'")['n'], 1)
        other, _ = self.app.security.login('admin', 'Example123')
        self.call('GET', 'documents/{}'.format(doc['id']), token=other)
        self.assertEqual(self.app.db.one("SELECT count(*) n FROM audit_log WHERE action='view_history_document'")['n'], 2)
        with patch('server.api.time.monotonic', return_value=time.monotonic() + 601):
            self.call('GET', 'pages/{}/image'.format(page), token=token)
        self.assertEqual(self.app.db.one("SELECT count(*) n FROM audit_log WHERE action='view_history_document'")['n'], 3)

    def test_region_independent_slot_and_sanitized_error(self):
        worker = self.app.worker
        self.assertTrue(worker.slots.acquire(False))
        self.assertTrue(worker.slots.acquire(False))
        try:
            with patch('server.queue_worker.recognize', return_value=('ok', 'stop', 0)):
                self.assertEqual(worker.region({}, 1, self.user['id'])[0], 'ok')
            with patch('server.queue_worker.recognize', side_effect=ServiceError('UPSTREAM', 'SECRET body', 502)):
                with self.assertRaises(ServiceError) as caught:
                    worker.region({}, 1, self.user['id'])
                self.assertNotIn('SECRET', caught.exception.message)
                self.assertEqual(worker.last_error['code'], 'UPSTREAM')
        finally:
            worker.slots.release()
            worker.slots.release()

    def test_region_per_user_limit(self):
        entered, release = threading.Event(), threading.Event()
        errors = []
        def recognize(*args):
            entered.set()
            release.wait(2)
            return 'ok', 'stop', 0
        def first():
            try:
                self.app.worker.region({}, 1, self.user['id'])
            except Exception as exc:
                errors.append(exc)
        with patch('server.queue_worker.recognize', side_effect=recognize):
            thread = threading.Thread(target=first)
            thread.start()
            try:
                self.assertTrue(entered.wait(1))
                with self.assertRaises(ServiceError) as caught:
                    self.app.worker.region({}, 1, self.user['id'])
                self.assertEqual((caught.exception.code, caught.exception.status), ('BUSY', 429))
            finally:
                release.set()
                thread.join(3)
        self.assertFalse(errors)

    def test_worker_survives_finish_operational_error(self):
        doc = self.create(count=2)
        worker = self.app.worker
        finish = worker.finish
        failed = threading.Event()
        def flaky(*args):
            if not failed.is_set():
                failed.set()
                raise sqlite3.OperationalError('database is locked')
            return finish(*args)
        with patch.object(worker, 'finish', side_effect=flaky):
            for page in (1, 2):
                self.call('PUT', 'documents/{}/pages/{}/image'.format(doc['id'], page), raw=PNG)
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                rows = self.app.db.query('SELECT status FROM pages ORDER BY page_no')
                if all(p['status'] == 'done' for p in rows):
                    break
                time.sleep(.02)
        self.assertTrue(failed.is_set())
        self.assertEqual([p['status'] for p in rows], ['done', 'done'])
        self.assertTrue(all(t.is_alive() for t in worker.threads))

    def test_purge_no_empty_audit_and_deletes_outside_transaction(self):
        self.assertEqual(purge(self.app.db, self.app.storage), 0)
        self.assertEqual(self.app.db.one("SELECT count(*) n FROM audit_log WHERE action='image_purge'")['n'], 0)
        doc = self.create()
        path, _ = self.app.storage.save(PNG, 'image/png')
        self.app.db.execute("UPDATE pages SET image_path=?,status='done'", (path,))
        old = (datetime.now().astimezone() - timedelta(days=100)).isoformat()
        self.app.db.execute('UPDATE documents SET created_at=?', (old,))
        delete = self.app.storage.delete
        def checked(relative):
            self.assertEqual(self.app.db._depth, 0)
            delete(relative)
        with patch.object(self.app.storage, 'delete', side_effect=checked):
            self.assertEqual(purge(self.app.db, self.app.storage), 1)

    def test_retry_cannot_race_image_maintenance(self):
        from server.maintenance import maintenance_lock
        doc = self.create()
        path, _ = self.app.storage.save(PNG, 'image/png')
        self.app.db.execute("UPDATE pages SET image_path=?,status='failed'", (path,))
        with maintenance_lock(self.temp.name) as acquired:
            self.assertTrue(acquired)
            with self.assertRaises(ServiceError) as caught:
                self.call('POST', 'documents/{}/pages/1/retry'.format(doc['id']))
            self.assertEqual((caught.exception.code, caught.exception.status), ('BUSY', 429))
        self.assertEqual(self.app.db.one('SELECT status FROM pages')['status'], 'failed')

    def test_replacement_cannot_delete_backup_snapshot_image(self):
        from server.maintenance import maintenance_lock
        doc = self.create()
        path, _ = self.app.storage.save(PNG, 'image/png')
        self.app.db.execute("UPDATE pages SET image_path=?,status='done'", (path,))
        with maintenance_lock(self.temp.name):
            with self.assertRaises(ServiceError) as caught:
                self.call('PUT', 'documents/{}/pages/1/image'.format(doc['id']), raw=PNG)
            self.assertEqual((caught.exception.code, caught.exception.status), ('BUSY', 429))
        self.assertEqual(self.app.db.one('SELECT image_path FROM pages')['image_path'], path)
        self.assertEqual(self.app.storage.read(path), PNG)
