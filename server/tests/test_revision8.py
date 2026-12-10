"""Revision 8 regression coverage; temporary databases and no upstream calls."""
from dbfixture import database, configure, sqlite_only, MYSQL
import json
import sqlite3
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

from server.api import Application, route_exists
from server.config import load_config
from server.db import Database, SCHEMA
from server.ocr_client import ServiceError
from server.runtime_settings import SPECS


class Migration8Test(unittest.TestCase):
    @sqlite_only
    def test_old_schema_upgrade_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            conn = sqlite3.connect(str(Path(folder) / 'ocr.db'))
            for statement in SCHEMA:
                conn.execute(statement)
            conn.execute('CREATE TABLE schema_version(version INTEGER NOT NULL)')
            conn.execute('INSERT INTO schema_version VALUES(1)')
            conn.execute("INSERT INTO settings VALUES('example','preserved')")
            conn.commit()
            conn.close()
            for _ in range(2):
                db = database(self, folder)
                try:
                    self.assertEqual(db.one('SELECT version FROM schema_version')['version'], 11)
                    self.assertEqual(db.query('SELECT * FROM favorites'), [])
                    self.assertEqual(db.one('SELECT value FROM settings')['value'], 'preserved')
                finally:
                    db.close()

    def test_future_version_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            db = database(self, folder)
            db.execute('UPDATE schema_version SET version=12')
            db.close()
            with self.assertRaises(ValueError):
                database(self, folder)

    @sqlite_only
    def test_failed_migration_rolls_back(self):
        with tempfile.TemporaryDirectory() as folder:
            conn = sqlite3.connect(str(Path(folder) / 'ocr.db'))
            for statement in SCHEMA:
                conn.execute(statement)
            conn.execute('CREATE TABLE schema_version(version INTEGER NOT NULL)')
            conn.execute('INSERT INTO schema_version VALUES(1)')
            conn.execute('CREATE VIEW favorites AS SELECT id FROM users')
            conn.commit()
            conn.close()
            # Open the fixture without migration so failure and rollback can be inspected.
            with patch.object(Database, 'migrate'):
                db = database(self, folder)
            try:
                with self.assertRaises(sqlite3.OperationalError):
                    db.migrate()
                self.assertEqual(db.one('SELECT version FROM schema_version')['version'], 1)
                db.execute('DROP VIEW favorites')
                db.migrate()
                self.assertEqual(db.one('SELECT version FROM schema_version')['version'], 11)
            finally:
                db.close()


class Revision8Test(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        config = load_config(environ={})
        config.data_dir, config.mock = self.temp.name, True
        with patch('server.api.QueueWorker.start'), patch('server.api.Retention.start'):
            self.app = Application(configure(self, config))
        self.addCleanup(self.app.close)
        self.db = self.app.db
        self.user, _ = self.app.security.create_user('owner', 'Owner', 'operator', 'Example123', False)
        self.admin, _ = self.app.security.create_user('admin', 'Admin', 'admin', 'Example123', False)
        self.other, _ = self.app.security.create_user('other', 'Other', 'operator', 'Example123', False)

    def call(self, method, path, data=None, user=None):
        with patch.object(self.app.security, 'authenticate', return_value=user or self.user):
            return self.app.dispatch(method, '/api/' + path, data or {}, b'', 'image/png',
                                     'test-session', '192.0.2.1', '')[0]

    def create(self, name='sample.png', count=1, user=None):
        return self.call('POST', 'documents', dict(name=name, page_count=count), user)['document']

    def endpoint(self, doc, suffix=''):
        return 'documents/{}{}'.format(doc['id'], suffix)

    def detail(self, doc, user=None):
        return self.call('GET', self.endpoint(doc), user=user)['document']

    def error(self, code, method, path, data=None, user=None, status=None):
        with self.assertRaises(ServiceError) as caught:
            self.call(method, path, data, user)
        self.assertEqual(caught.exception.code, code)
        if status is not None:
            self.assertEqual(caught.exception.status, status)
        return caught.exception

    def ready(self, doc, states=None):
        path, _ = self.app.storage.save(b'\x89PNG\r\n\x1a\nfictional', 'image/png')
        states = states or ['done'] * len(doc['pages'])
        for page, state in zip(doc['pages'], states):
            self.db.execute('UPDATE pages SET status=?,text=?,model_text=?,image_path=?,image_mime=?,image_purged_at=NULL WHERE id=?',
                            (state, 'original', 'original', path, 'image/png', page['id']))

    def snapshot(self, doc):
        return (self.db.one('SELECT * FROM documents WHERE id=?', (doc['id'],)),
                self.db.query('SELECT * FROM pages WHERE document_id=? ORDER BY page_no', (doc['id'],)),
                self.db.query('SELECT * FROM audit_log'))

    def test_favorite_is_personal_and_version_independent(self):
        doc = self.create()
        path = self.endpoint(doc, '/favorite')
        self.assertTrue(route_exists('PUT', '/api/' + path))
        self.assertEqual(self.call('PUT', path, {'favorite': True}, self.admin), {'ok': True, 'favorite': True})
        self.assertTrue(self.detail(doc, self.admin)['favorite'])
        self.assertFalse(self.detail(doc)['favorite'])
        self.assertEqual(self.detail(doc)['version'], doc['version'])
        self.call('PUT', path, {'favorite': True}, self.admin)
        self.assertEqual(len(self.db.query('SELECT * FROM favorites')), 1)
        self.assertEqual(self.call('GET', 'documents?favorite=1', user=self.admin)['total'], 1)
        self.assertEqual(self.call('GET', 'documents?favorite=1')['total'], 0)
        self.call('PUT', path, {'favorite': False}, self.admin)
        self.assertFalse(self.detail(doc, self.admin)['favorite'])
        self.error('BAD_REQUEST', 'PUT', path, {'favorite': 1})
        self.error('NOT_FOUND', 'PUT', path, {'favorite': True}, self.other, 404)
        rows = self.db.query("SELECT * FROM audit_log WHERE action='favorite'")
        self.assertEqual(len(rows), 3)
        self.assertEqual(json.loads(rows[-1]['detail_json']), {'favorite': False})

    def test_recognition_summary_and_history_agree_for_all_states(self):
        cases = [([], 'waiting'), (['waiting'], 'waiting'), (['waiting', 'done'], 'running'),
                 (['queued'], 'running'), (['recognizing', 'failed'], 'running'),
                 (['done'], 'done'), (['failed', 'done'], 'needs'), (['empty'], 'needs'),
                 (['truncated'], 'needs'), (['cancelled'], 'needs')]
        for states, expected in cases:
            with self.subTest(states=states):
                doc = self.create('state.PDF', max(1, len(states)))
                self.db.execute('DELETE FROM pages WHERE document_id=?', (doc['id'],))
                for number, state in enumerate(states, 1):
                    self.db.execute('INSERT INTO pages(document_id,page_no,status) VALUES(?,?,?)',
                                    (doc['id'], number, state))
                self.assertEqual(self.detail(doc)['recognition'], expected)
                self.assertEqual(self.detail(doc)['kind'], 'pdf')
                for recognition in ('waiting', 'running', 'needs', 'done'):
                    ids = [item['id'] for item in self.call('GET', 'documents?recognition=' + recognition)['items']]
                    self.assertEqual(doc['id'] in ids, recognition == expected)

    def test_filters_order_and_invalid_values(self):
        older = self.create('older.PDF')
        newer = self.create('newer.png', user=self.admin)
        self.db.execute('UPDATE documents SET created_at=? WHERE id=?', ('2026-11-17T10:00:00+00:00', older['id']))
        self.db.execute('UPDATE documents SET created_at=? WHERE id=?', ('2026-11-18T10:00:00+00:00', newer['id']))
        for order, expected in [('asc', [older['id'], newer['id']]), ('desc', [newer['id'], older['id']])]:
            self.assertEqual([d['id'] for d in self.call('GET', 'documents?order=' + order, user=self.admin)['items']], expected)
        self.assertEqual(self.call('GET', 'documents?mine=1', user=self.admin)['items'][0]['id'], newer['id'])
        self.assertEqual(self.call('GET', 'documents?kind=pdf', user=self.admin)['items'][0]['id'], older['id'])
        self.assertEqual(self.call('GET', 'documents?kind=image')['total'], 0)
        self.assertEqual(self.detail(newer, self.admin)['kind'], 'image')
        for query in ('mine=0', 'mine=true', 'favorite=false', 'favorite=0', 'kind=PDF', 'kind=txt',
                      'recognition=bad', 'order=up', 'order=', 'mine=', 'favorite=', 'kind=', 'recognition='):
            with self.subTest(query=query):
                self.error('BAD_REQUEST', 'GET', 'documents?' + query, status=400)

    def test_closed_batch_owner_can_edit_and_worker_can_process(self):
        doc = self.create()
        self.ready(doc)
        self.db.execute("UPDATE batches SET status='closed' WHERE id=?", (doc['batch_id'],))
        self.assertTrue(self.detail(doc)['editable'])
        self.call('PUT', self.endpoint(doc), {'version': doc['version'], 'name': 'renamed.png'})
        self.call('POST', self.endpoint(doc, '/pages/1/retry'))
        self.app.worker.process(doc['pages'][0]['id'])
        self.assertEqual(self.detail(doc)['pages'][0]['status'], 'done')
        self.assertFalse(self.detail(doc, self.admin)['editable'])
        self.error('FORBIDDEN', 'PUT', self.endpoint(doc), {'version': 2, 'name': 'no'}, self.admin, 403)

    def test_daily_quota_across_days_batches_owners_and_deletions(self):
        self.app.config.base.max_documents_per_batch = 1
        self.app.config.base.max_pages_per_batch = 2
        first = self.create(count=2)
        self.error('QUOTA_EXCEEDED', 'POST', 'documents', {'name': 'next', 'page_count': 1}, status=413)
        self.db.execute("UPDATE batches SET status='closed' WHERE id=?", (first['batch_id'],))
        self.error('QUOTA_EXCEEDED', 'POST', 'documents', {'name': 'new batch', 'page_count': 1})
        self.create(user=self.other)
        yesterday = (datetime.now().astimezone() - timedelta(days=1)).isoformat()
        self.db.execute('UPDATE documents SET created_at=? WHERE id=?', (yesterday, first['id']))
        second = self.create(count=2)
        self.call('DELETE', self.endpoint(second))
        self.create(count=2)

    def test_daily_page_quota_without_document_quota(self):
        self.app.config.base.max_documents_per_batch = 10
        self.app.config.base.max_pages_per_batch = 2
        self.create()
        self.error('QUOTA_EXCEEDED', 'POST', 'documents', {'name': 'too many', 'page_count': 2})
        self.create()

    def test_done_retry_manual_edit_and_review_reset(self):
        doc = self.create()
        self.ready(doc)
        self.db.execute("UPDATE documents SET review_status='reviewed' WHERE id=?", (doc['id'],))
        path = self.endpoint(doc, '/pages/1/retry')
        self.db.execute("UPDATE pages SET text='manual' WHERE document_id=?", (doc['id'],))
        before = self.snapshot(doc)
        self.error('MANUAL_EDIT', 'POST', path, status=409)
        self.assertEqual(before, self.snapshot(doc))
        self.db.execute("UPDATE pages SET text=model_text WHERE document_id=?", (doc['id'],))
        self.assertEqual(self.call('POST', path)['page']['status'], 'queued')
        detail = self.detail(doc)
        self.assertEqual(detail['review_status'], 'pending')
        self.assertEqual(detail['version'], doc['version'] + 1)
        self.assertEqual(len(self.db.query("SELECT * FROM audit_log WHERE action='review_reset'")), 1)
        self.error('CONFLICT', 'POST', path)

    def test_recognize_atomic_manual_edit_and_success(self):
        doc = self.create(count=2)
        self.ready(doc)
        path = self.endpoint(doc, '/recognize')
        self.assertTrue(route_exists('POST', '/api/' + path))
        self.db.execute("UPDATE documents SET review_status='reviewed' WHERE id=?", (doc['id'],))
        self.db.execute("UPDATE pages SET text='manual' WHERE id=?", (doc['pages'][1]['id'],))
        before = self.snapshot(doc)
        error = self.error('MANUAL_EDIT', 'POST', path, {'scope': 'all'}, status=409)
        self.assertEqual(error.response()['error']['details']['pages'], [2])
        self.assertEqual(before, self.snapshot(doc))
        self.assertTrue(self.app.worker.queue.empty())
        self.db.execute('UPDATE pages SET text=model_text WHERE document_id=?', (doc['id'],))
        result = self.call('POST', path, {'scope': 'all'})['document']
        self.assertEqual([p['status'] for p in result['pages']], ['queued', 'queued'])
        self.assertEqual(result['review_status'], 'pending')
        self.assertEqual(result['version'], doc['version'] + 1)
        self.assertEqual(self.app.worker.queue.qsize(), 2)
        event = self.db.one("SELECT detail_json FROM audit_log WHERE action='recognize_request'")
        self.assertEqual(json.loads(event['detail_json']), {'scope': 'all', 'pages': [1, 2]})
        self.assertEqual(len(self.db.query("SELECT * FROM audit_log WHERE action='review_reset'")), 1)

    def test_abnormal_scope_and_failure_paths_are_atomic(self):
        doc = self.create(count=2)
        self.ready(doc, ['done', 'failed'])
        path = self.endpoint(doc, '/recognize')
        self.db.execute("UPDATE pages SET text='manual' WHERE id=?", (doc['pages'][0]['id'],))
        before = self.snapshot(doc)
        for data in ({}, {'scope': 'bad'}, {'scope': []}):
            self.error('BAD_REQUEST', 'POST', path, data, status=400)
        self.assertEqual(before, self.snapshot(doc))
        self.db.execute("UPDATE pages SET status='recognizing' WHERE id=?", (doc['pages'][0]['id'],))
        before = self.snapshot(doc)
        self.error('BUSY_DOCUMENT', 'POST', path, {'scope': 'abnormal'}, status=409)
        self.assertEqual(before, self.snapshot(doc))
        self.db.execute("UPDATE pages SET status='done' WHERE id=?", (doc['pages'][0]['id'],))
        self.db.execute('UPDATE pages SET image_path=NULL,image_purged_at=? WHERE id=?',
                        ('2026-11-18', doc['pages'][1]['id']))
        before = self.snapshot(doc)
        self.error('IMAGE_PURGED', 'POST', path, {'scope': 'abnormal'}, status=410)
        self.assertEqual(before, self.snapshot(doc))
        self.ready(doc, ['done', 'failed'])
        result = self.call('POST', path, {'scope': 'abnormal'})['document']
        self.assertEqual([p['status'] for p in result['pages']], ['done', 'queued'])
        self.db.execute("UPDATE pages SET status='done' WHERE document_id=?", (doc['id'],))
        self.error('BAD_REQUEST', 'POST', path, {'scope': 'abnormal'}, status=400)
        self.error('FORBIDDEN', 'POST', path, {'scope': 'all'}, self.admin, 403)

    def test_retry_purged_missing_image_and_maintenance(self):
        from server.maintenance import maintenance_lock
        doc = self.create()
        path = self.endpoint(doc, '/pages/1/retry')
        self.ready(doc)
        self.db.execute('UPDATE pages SET image_purged_at=?,image_path=NULL WHERE document_id=?', ('old', doc['id']))
        self.error('IMAGE_PURGED', 'POST', path, status=410)
        self.ready(doc)
        self.db.execute('UPDATE pages SET image_purged_at=NULL WHERE document_id=?', (doc['id'],))
        with maintenance_lock(self.temp.name):
            self.error('BUSY', 'POST', self.endpoint(doc, '/recognize'), {'scope': 'all'}, status=429)
        self.assertEqual(self.detail(doc)['pages'][0]['status'], 'done')

    def test_defaults_labels_and_limit_boundaries(self):
        self.assertEqual(self.app.config.max_file_bytes, 300 * 1024 * 1024)
        self.assertEqual(self.app.config.max_pages, 500)
        self.assertEqual(SPECS['max_pages']['max'], 2000)
        self.app.config.base.max_pages = 30
        self.assertEqual(SPECS['max_documents_per_batch']['label'], '每人每日材料数上限')
        self.assertEqual(SPECS['max_pages_per_batch']['label'], '每人每日页数上限')
        self.create(count=30)
        self.error('TOO_LARGE', 'POST', 'documents', {'name': 'large', 'page_count': 31}, status=413)


if __name__ == '__main__':
    unittest.main()
