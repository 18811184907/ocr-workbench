"""HTTP contract v2 integration tests against isolated, fictional data."""
from dbfixture import database, configure, sqlite_only, MYSQL
import base64
from datetime import datetime, timedelta
import http.client
import json
from pathlib import Path
import re
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from server.app import create_server
from server.config import load_config
from test_backend import PNG, running


class V2Test(unittest.TestCase):
    def test_mysql_password_is_redacted_from_request_logs(self):
        secret = 'fictional-db-log-secret'
        self.server.application.config.base.mysql_password = secret
        with self.assertLogs('ocr.server', level='INFO') as logs:
            self.call('GET', '/' + secret)
            status, health, _ = self.call('GET', '/api/health')
        self.assertEqual(status, 200)
        self.assertNotIn(secret, '\n'.join(logs.output))
        self.assertNotIn(secret, json.dumps(health))

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.config = load_config(environ={})
        self.config.data_dir = self.folder.name
        self.config.mock = True
        # 用例按并发 2 设计（如 3 页里须有 1 页排队），不随默认值变化。
        self.config.max_concurrency = 2
        self.server = create_server(configure(self, self.config), port=0, mock=True)
        self.runner = running(self.server)
        self.runner.__enter__()
        self.addCleanup(self.runner.__exit__, None, None, None)
        self.password = 'Fictional1234'
        self.user, _ = self.server.security.create_user(
            'alice', 'Alice', 'operator', self.password, must_change=False)
        self.admin, _ = self.server.security.create_user(
            'admin', 'Admin', 'admin', self.password, must_change=False)
        self.cookie = self.login('alice')

    def request(self, method, path, data=None, cookie=None, csrf=True,
                raw=None, mime='application/json', headers=None):
        request_headers = {'Content-Type': mime}
        if csrf:
            request_headers['X-OCR-Request'] = '1'
        if cookie:
            request_headers['Cookie'] = cookie
        if headers:
            request_headers.update(headers)
        body = raw if raw is not None else (
            json.dumps(data).encode('utf-8') if data is not None else None)
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=5)
        try:
            conn.request(method, path, body=body, headers=request_headers)
            response = conn.getresponse()
            payload = response.read()
            response_headers = dict(response.getheaders())
            value = json.loads(payload) if payload and response.getheader('Content-Type', '').startswith('application/json') else payload
            return response.status, value, response_headers
        finally:
            conn.close()

    def login(self, username, password=None):
        status, value, headers = self.request('POST', '/api/auth/login', {
            'username': username, 'password': password or self.password})
        self.assertEqual(status, 200, value)
        cookie = headers['Set-Cookie']
        for part in ('HttpOnly', 'SameSite=Strict', 'Path=/'):
            self.assertIn(part, cookie)
        self.assertNotIn('password_hash', value['user'])
        return cookie.split(';', 1)[0]

    def call(self, method, path, data=None, **kwargs):
        return self.request(method, path, data, cookie=kwargs.pop('cookie', self.cookie), **kwargs)

    def create_document(self, name='sample.png', page_count=1):
        status, value, _ = self.call('POST', '/api/documents', {'name': name, 'page_count': page_count})
        self.assertEqual(status, 200, value)
        return value['document']

    def get_document(self, document):
        status, value, _ = self.call('GET', '/api/documents/{}'.format(document['id']))
        self.assertEqual(status, 200, value)
        return value['document']

    def wait_document(self, document, statuses=('done',)):
        deadline = time.monotonic() + 6
        while time.monotonic() < deadline:
            result = self.get_document(document)
            if all(page['status'] in statuses for page in result['pages']):
                return result
            time.sleep(.02)
        self.fail('Page state did not settle: {}'.format(result['pages']))

    def upload(self, document, page_no=1):
        status, value, _ = self.call('PUT', '/api/documents/{}/pages/{}/image'.format(document['id'], page_no),
                                     raw=PNG, mime='image/png')
        self.assertEqual(status, 200, value)
        return value

    def upload_status(self, document, page_no):
        return self.call('PUT', '/api/documents/{}/pages/{}/image'.format(document['id'], page_no),
                         raw=PNG, mime='image/png')[0]

    # 契约修订 2：取消也作用于未上传页；已取消页上传 409；未上传页重试回到 waiting。
    def test_cancel_waiting_pages_then_retry_and_upload(self):
        document = self.create_document('partial.png', page_count=2)
        self.upload(document, 1)
        path = '/api/documents/{}'.format(document['id'])
        self.assertEqual(self.call('POST', path + '/cancel', {})[0], 200)
        detail = self.get_document(document)
        self.assertEqual(detail['pages'][1]['status'], 'cancelled')
        self.assertNotEqual(detail['recognition'], 'running')
        self.assertEqual(self.upload_status(document, 2), 409)
        self.assertEqual(self.call('POST', path + '/pages/2/retry', {})[0], 200)
        self.assertEqual(self.get_document(document)['pages'][1]['status'], 'waiting')
        self.assertEqual(self.upload_status(document, 2), 200)

    def test_health_csrf_unknown_route_and_headers(self):
        status, health, headers = self.request('GET', '/api/health')
        self.assertEqual(status, 200)
        self.assertEqual(set(health), {'ok', 'version', 'mode', 'db'})
        self.assertEqual(health['db'], 'mysql' if MYSQL else 'sqlite')
        self.assertEqual(health['mode'], 'mock')
        self.assertEqual(headers['Cache-Control'], 'no-store')
        for name, value in [('X-Content-Type-Options', 'nosniff'), ('X-Frame-Options', 'DENY'),
                            ('Referrer-Policy', 'no-referrer')]:
            self.assertEqual(headers[name], value)
        self.assertIn("style-src 'self' 'unsafe-inline'", headers['Content-Security-Policy'])
        status, value, _ = self.request('POST', '/api/auth/login', {
            'username': 'alice', 'password': self.password}, csrf=False)
        self.assertEqual((status, value['error']['code']), (403, 'CSRF'))
        for path in ['/api/no-such-route', '/api/ocr/page']:
            status, value, _ = self.call('POST', path, {})
            self.assertEqual((status, value['error']['code']), (404, 'NOT_FOUND'))
            status, value, _ = self.request('GET', path)
            self.assertEqual((status, value['error']['code']), (404, 'NOT_FOUND'))
        for method, path in [('DELETE', '/api/health'), ('PUT', '/api/auth/me'), ('POST', '/api/admin/stats')]:
            status, value, _ = self.request(method, path, {})
            self.assertEqual((status, value['error']['code']), (404, 'NOT_FOUND'))
        self.assertEqual(self.request('POST', '/api/unknown', {}, csrf=False)[0], 403)

    def test_head_health_and_authenticated_me(self):
        for path, cookie in [('/api/health', None), ('/api/auth/me', self.cookie)]:
            status, body, headers = self.request('HEAD', path, cookie=cookie)
            self.assertEqual(status, 200)
            self.assertEqual(body, b'')
            self.assertEqual(headers['Cache-Control'], 'no-store')
        self.assertEqual(self.request('HEAD', '/api/auth/me')[0], 401)

    def test_model_original_and_page_reorder(self):
        document = self.create_document(page_count=2)
        self.upload(document, 1)
        self.upload(document, 2)
        document = self.wait_document(document)
        original = document['pages'][0]['text']
        self.assertEqual(document['pages'][0].get('model_text'), original)
        path = '/api/documents/{}'.format(document['id'])
        self.call('PUT', path + '/pages/1/text', {
            'version': document['pages'][0]['version'], 'text': 'Human correction'})
        document = self.get_document(document)
        self.assertEqual(document['pages'][0]['model_text'], original)
        self.call('POST', path + '/review', {
            'version': document['version'], 'acknowledged_warnings': True})
        document = self.get_document(document)
        ids = [p['id'] for p in document['pages']][::-1]
        for invalid in ([], [ids[0], ids[0]], [ids[0], 999999], [True, ids[1]], 'bad'):
            self.assertEqual(self.call('PUT', path + '/order', {
                'version': document['version'], 'page_ids': invalid})[0], 400)
        status, result, _ = self.call('PUT', path + '/order', {
            'version': document['version'], 'page_ids': ids})
        self.assertEqual(status, 200, result)
        reordered = result['document']
        self.assertEqual([p['id'] for p in reordered['pages']], ids)
        self.assertEqual([p['page_no'] for p in reordered['pages']], [1, 2])
        self.assertEqual(reordered['version'], document['version'] + 1)
        self.assertEqual(reordered['review_status'], 'pending')
        self.assertEqual(reordered['pages'][1]['text'], 'Human correction')
        self.assertEqual(self.call('PUT', path + '/order', {
            'version': document['version'], 'page_ids': ids})[0], 409)
        actions = [r['action'] for r in self.server.db.query(
            'SELECT action FROM audit_log WHERE document_id=?', (document['id'],))]
        self.assertEqual(actions.count('page_reorder'), 1)
        self.assertIn('review_reset', actions)

    def test_session_logout_idle_absolute_and_password_change(self):
        second = self.login('alice')
        status, value, _ = self.call('POST', '/api/auth/password', {
            'old_password': self.password, 'new_password': 'Changed1234'})
        self.assertEqual(status, 200, value)
        self.assertEqual(self.call('GET', '/api/auth/me', cookie=second)[0], 401)
        self.assertEqual(self.call('GET', '/api/auth/me')[0], 200)
        self.assertEqual(self.call('POST', '/api/auth/logout', {})[0], 200)
        self.assertEqual(self.call('GET', '/api/auth/me')[0], 401)
        self.cookie = self.login('alice', 'Changed1234')
        old = (datetime.now().astimezone() - timedelta(minutes=31)).isoformat()
        with self.server.db.transaction():
            self.server.db.execute('UPDATE sessions SET last_seen=?', (old,))
        self.assertEqual(self.call('GET', '/api/auth/me')[0], 401)
        self.cookie = self.login('alice', 'Changed1234')
        old = (datetime.now().astimezone() - timedelta(hours=13)).isoformat()
        with self.server.db.transaction():
            self.server.db.execute('UPDATE sessions SET created_at=?', (old,))
        self.assertEqual(self.call('GET', '/api/auth/me')[0], 401)

    def test_must_change_password_gate(self):
        self.server.security.create_user('newuser', 'New User', 'operator', self.password)
        cookie = self.login('newuser')
        status, value, _ = self.call('GET', '/api/batches/current', cookie=cookie)
        self.assertEqual((status, value['error']['code']), (403, 'PASSWORD_CHANGE_REQUIRED'))
        self.assertEqual(self.call('GET', '/api/auth/me', cookie=cookie)[0], 200)
        self.assertEqual(self.call('POST', '/api/auth/password', {
            'old_password': self.password, 'new_password': 'Different1234'}, cookie=cookie)[0], 200)
        self.assertEqual(self.call('GET', '/api/batches/current', cookie=cookie)[0], 200)

    def test_document_full_lifecycle_conflict_and_history(self):
        document = self.create_document()
        self.assertEqual(document['pages'][0]['status'], 'waiting')
        self.upload(document)
        document = self.wait_document(document)
        page = document['pages'][0]
        self.assertTrue(page['text'])
        status, raw, headers = self.call('GET', page['image_url'])
        self.assertEqual((status, raw), (200, PNG))
        self.assertEqual(headers['Cache-Control'], 'private, no-store')
        status, value, _ = self.call('POST', '/api/documents/{}/review'.format(document['id']), {
            'version': document['version'], 'acknowledged_warnings': True})
        self.assertEqual(status, 200, value)
        document = self.get_document(document)
        self.assertEqual(document['review_status'], 'reviewed')
        endpoint = '/api/documents/{}/pages/1/text'.format(document['id'])
        status, value, _ = self.call('PUT', endpoint, {'version': page['version'], 'text': 'Edited confidential text'})
        self.assertEqual(status, 200, value)
        document = self.get_document(document)
        self.assertEqual(document['review_status'], 'pending')
        self.assertTrue(document['pages'][0]['model_text_changed'])
        status, conflict, _ = self.call('PUT', endpoint, {'version': page['version'], 'text': 'stale'})
        self.assertEqual((status, conflict['error']['code']), (409, 'CONFLICT'))
        self.assertIn('document', conflict)
        status, value, _ = self.call('PUT', '/api/documents/{}'.format(document['id']), {
            'version': document['version'], 'category': 'contract',
            'fields': [{'name': 'company', 'value': 'Fictional Company'}], 'checklist': ['户名', '账号']})
        self.assertEqual(status, 200, value)
        document = self.get_document(document)
        self.assertEqual(document['category'], 'contract')
        self.assertEqual(self.call('POST', '/api/documents/{}/review'.format(document['id']), {
            'version': document['version'], 'acknowledged_warnings': True})[0], 200)
        self.assertEqual(self.call('POST', '/api/documents/{}/export'.format(document['id']), {
            'format': 'txt', 'masked': True})[0], 200)
        document = self.get_document(document)
        self.assertEqual(document['export_count'], 1)
        status, value, _ = self.call('POST', '/api/batches/{}/close'.format(document['batch_id']), {})
        self.assertEqual(status, 200, value)
        self.assertEqual(value['summary']['total'], 1)
        self.assertEqual(value['summary']['reviewed'], 1)
        self.assertTrue(self.get_document(document)['editable'])
        self.assertNotEqual(self.call('GET', '/api/batches/current')[1]['batch']['id'], document['batch_id'])
        status, value, _ = self.call('GET', '/api/documents?q=sample&category=contract&recognition=done&page_size=1')
        self.assertEqual(status, 200, value)
        self.assertEqual(value['total'], 1)
        self.assertEqual(value['items'][0]['username'], 'alice')
        actions = [row['action'] for row in self.server.db.query('SELECT action FROM audit_log')]
        for action in ('batch_open', 'document_create', 'page_upload', 'recognize_done', 'text_edit',
                       'review_reset', 'fields_update', 'category_change', 'review_confirm', 'export', 'batch_close'):
            self.assertIn(action, actions)

    def test_ownership_admin_read_only_and_last_admin(self):
        document = self.create_document()
        self.server.security.create_user('bob', 'Bob', 'operator', self.password, must_change=False)
        bob = self.login('bob')
        path = '/api/documents/{}'.format(document['id'])
        for method, suffix, body in [('GET', '', None), ('PUT', '', {'version': 1, 'name': 'other'}),
                                     ('PUT', '/pages/1/text', {'version': 1, 'text': 'other'})]:
            self.assertEqual(self.call(method, path + suffix, body, cookie=bob)[0], 404)
        admin = self.login('admin')
        status, value, _ = self.call('GET', path, cookie=admin)
        self.assertEqual(status, 200, value)
        self.assertFalse(value['document']['editable'])
        for method, suffix, body in [('PUT', '/pages/1/text', {'version': 1, 'text': 'other'}),
                                     ('PUT', '', {'version': 1, 'fields': []}),
                                     ('POST', '/review', {'version': 1, 'acknowledged_warnings': True})]:
            self.assertEqual(self.call(method, path + suffix, body, cookie=admin)[0], 403)
        status, value, _ = self.call('PUT', '/api/admin/users/{}'.format(self.admin['id']), {'disabled': True}, cookie=admin)
        self.assertEqual((status, value['error']['code']), (409, 'LAST_ADMIN'))
        self.assertEqual(self.call('PUT', '/api/admin/users/{}'.format(self.admin['id']), {'role': 'operator'}, cookie=admin)[0], 409)
        self.assertEqual(self.call('GET', '/api/admin/users')[0], 403)

    def test_magic_type_and_upload_limits(self):
        document = self.create_document()
        path = '/api/documents/{}/pages/1/image'.format(document['id'])
        for raw, mime in [(PNG, 'image/jpeg'), (b'bad', 'image/png'), (b'GIF89a', 'image/gif')]:
            status, value, _ = self.call('PUT', path, raw=raw, mime=mime)
            self.assertEqual((status, value['error']['code']), (415, 'UNSUPPORTED_TYPE'))
        self.assertEqual(self.call('POST', '/api/documents', {'name': 'too-many', 'page_count': 501})[0], 413)
        self.assertEqual(self.call('POST', '/api/documents', {'name': 'bad', 'page_count': 0})[0], 400)
        status, _, _ = self.call('PUT', path, raw=b'', mime='image/png',
                                  headers={'Content-Length': str(self.config.max_image_bytes + 1)})
        self.assertEqual(status, 413)

    def test_retry_cancel_busy_batch_restore_and_region(self):
        document = self.create_document('fail.png')
        self.upload(document)
        document = self.wait_document(document, ('failed',))
        path = '/api/documents/{}'.format(document['id'])
        self.assertEqual(self.call('POST', path + '/pages/1/retry', {})[0], 200)
        document = self.wait_document(document, ('failed',))
        self.assertEqual(document['pages'][0]['attempts'], 2)
        self.assertEqual(self.call('POST', path + '/review', {'version': document['version'], 'acknowledged_warnings': True})[0], 409)
        good = self.create_document()
        self.upload(good)
        good = self.wait_document(good)
        path = '/api/documents/{}'.format(good['id'])
        self.call('PUT', path + '/pages/1/text', {'version': good['pages'][0]['version'], 'text': 'Manual edit'})
        self.assertEqual(self.call('POST', path + '/pages/1/restore', {})[0], 200)
        restored = self.get_document(good)
        self.assertFalse(restored['pages'][0]['model_text_changed'])
        status, value, _ = self.call('POST', path + '/pages/1/region', {
            'image': 'data:image/png;base64,' + base64.b64encode(PNG).decode('ascii')})
        self.assertEqual(status, 200, value)
        self.assertTrue(value['text'])
        self.assertEqual(self.get_document(good)['pages'][0]['text'], restored['pages'][0]['text'])
        entered, release = threading.Event(), threading.Event()
        def blocked(*args, **kwargs):
            entered.set()
            release.wait(4)
            return 'discard this result', 'stop', None
        with patch('server.queue_worker.recognize', blocked):
            queued = self.create_document('cancel.png', page_count=3)
            for number in (1, 2, 3):
                self.upload(queued, number)
            self.assertTrue(entered.wait(2))
            self.assertIn('queued', [page['status'] for page in self.get_document(queued)['pages']])
            self.assertEqual(self.call('POST', '/api/batches/{}/close'.format(queued['batch_id']), {})[0], 409)
            self.assertEqual(self.call('POST', '/api/documents/{}/cancel'.format(queued['id']), {})[0], 200)
            release.set()
            cancelled = self.wait_document(queued, ('cancelled',))
        self.assertNotEqual(cancelled['pages'][0]['text'], 'discard this result')
        self.assertEqual(self.call('POST', '/api/documents/{}/pages/1/retry'.format(queued['id']), {})[0], 200)
        retried = self.wait_document(queued, ('done', 'cancelled'))
        self.assertEqual(retried['pages'][0]['status'], 'done')

    def test_admin_settings_users_audit_stats_and_private_logs(self):
        admin = self.login('admin')
        status, value, _ = self.call('PUT', '/api/admin/settings', {
            'image_retention_days': 7, 'session_idle_minutes': 5}, cookie=admin)
        self.assertEqual(status, 200, value)
        self.assertEqual(self.call('PUT', '/api/admin/settings', {'image_retention_days': 0}, cookie=admin)[0], 400)
        status, value, _ = self.call('POST', '/api/admin/users', {
            'username': 'created', 'display_name': '=FORMULA()', 'role': 'operator'}, cookie=admin)
        self.assertEqual(status, 200, value)
        self.assertEqual(len(value['temporary_password']), 12)
        temporary = value['temporary_password']
        created_id = value['user']['id']
        self.assertNotIn('password_hash', value['user'])
        created_cookie = self.login('created', temporary)
        self.assertEqual(self.call('PUT', '/api/admin/users/{}'.format(created_id), {'disabled': True}, cookie=admin)[0], 200)
        self.assertEqual(self.call('GET', '/api/auth/me', cookie=created_cookie)[0], 401)
        self.assertEqual(self.call('POST', '/api/admin/users/{}/reset-password'.format(created_id), {}, cookie=admin)[0], 200)
        status, users, _ = self.call('GET', '/api/admin/users', cookie=admin)
        self.assertEqual(status, 200)
        self.assertNotIn('password_hash', json.dumps(users))
        status, stats, _ = self.call('GET', '/api/admin/stats', cookie=admin)
        self.assertEqual(status, 200, stats)
        for key in ('users', 'documents_total', 'documents_today', 'pages_today', 'queue_depth',
                    'recognizing', 'failed_today', 'disk', 'model'):
            self.assertIn(key, stats)
        with self.assertLogs('ocr.server', level='INFO') as captured:
            self.login('alice')
            document = self.create_document()
            self.call('PUT', '/api/documents/{}/pages/1/text'.format(document['id']), {
                'version': document['pages'][0]['version'], 'text': 'Highly confidential recognition text'})
            self.call('GET', '/api/documents?q=SecretQuery123')
        log = '\n'.join(captured.output)
        for secret in (self.password, self.cookie, temporary, 'Highly confidential recognition text', 'SecretQuery123'):
            self.assertNotIn(secret, log)
        status, audit, _ = self.call('GET', '/api/admin/audit?action=text_edit&page_size=1', cookie=admin)
        self.assertEqual(status, 200, audit)
        self.assertEqual(audit['total'], 1)
        self.assertNotIn('Highly confidential recognition text', json.dumps(audit))
        status, csv_body, _ = self.call('GET', '/api/admin/audit/export', cookie=admin)
        self.assertEqual(status, 200)
        self.assertTrue(csv_body.startswith(b'\xef\xbb\xbf'))

    def test_history_sql_parameters_and_soft_delete(self):
        document = self.create_document("literal' OR 1=1 --")
        status, value, _ = self.call('GET', '/api/documents?q=%27%20OR%201%3D1%20--')
        self.assertEqual(status, 200, value)
        self.assertEqual(value['total'], 1)
        self.assertEqual(self.call('DELETE', '/api/documents/{}'.format(document['id']))[0], 200)
        self.assertEqual(self.call('GET', '/api/documents/{}'.format(document['id']))[0], 404)
        self.assertEqual(self.call('GET', '/api/documents')[1]['total'], 0)
        row = self.server.db.one('SELECT deleted_at FROM documents WHERE id=?', (document['id'],))
        self.assertTrue(row['deleted_at'])

    def test_startup_recovers_recognizing_and_concurrent_requests(self):
        from concurrent.futures import ThreadPoolExecutor
        document = self.create_document()
        self.upload(document)
        document = self.wait_document(document)
        page_id = document['pages'][0]['id']
        with self.server.db.transaction():
            self.server.db.execute("UPDATE pages SET status='recognizing' WHERE id=?", (page_id,))
        self.runner.__exit__(None, None, None)
        entered, release = threading.Event(), threading.Event()
        def blocked(*args, **kwargs):
            entered.set()
            release.wait(4)
            return 'Recovered result', 'stop', None
        with patch('server.queue_worker.recognize', blocked):
            self.server = create_server(configure(self, self.config), port=0, mock=True)
            self.runner = running(self.server)
            self.runner.__enter__()
            self.addCleanup(self.runner.__exit__, None, None, None)
            self.assertTrue(entered.wait(2))
            self.assertEqual(self.server.db.one('SELECT status FROM pages WHERE id=?', (page_id,))['status'], 'recognizing')
            release.set()
            recovered = self.wait_document(document)
        self.assertEqual(recovered['pages'][0]['text'], 'Recovered result')
        self.assertEqual(recovered['pages'][0]['attempts'], 2)
        def create(number):
            return self.call('POST', '/api/documents', {'name': 'parallel-{}'.format(number), 'page_count': 1})[0]
        with ThreadPoolExecutor(max_workers=5) as pool:
            self.assertEqual(list(pool.map(create, range(10))), [200] * 10)

    def test_field_audit_redacts_values(self):
        document = self.create_document()
        status, value, _ = self.call('PUT', '/api/documents/{}'.format(document['id']), {
            'version': document['version'], 'fields': [{'name': 'company', 'value': 'SecretCompanyName'}]})
        self.assertEqual(status, 200, value)
        row = self.server.db.one("SELECT detail_json FROM audit_log WHERE action='fields_update' ORDER BY id DESC LIMIT 1")
        self.assertIn('company', row['detail_json'])
        self.assertIn('Secret', row['detail_json'])
        self.assertNotIn('SecretCompanyName', row['detail_json'])

    def test_audit_csv_formula_injection_guard(self):
        import csv
        import io
        self.server.security.create_user('=Formula123', 'Fictional', 'operator', self.password, must_change=False)
        self.login('=Formula123')
        admin = self.login('admin')
        status, body, _ = self.call('GET', '/api/admin/audit/export?action=login', cookie=admin)
        self.assertEqual(status, 200)
        rows = list(csv.DictReader(io.StringIO(body.decode('utf-8-sig'))))
        self.assertTrue(any(row['username'] == "'=Formula123" for row in rows))

    def test_force_close_and_preserve_edits_during_recognition(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(*args, **kwargs):
            entered.set()
            release.wait(4)
            return 'Model output', 'stop', None
        with patch('server.queue_worker.recognize', blocked):
            document = self.create_document('working.png')
            self.upload(document)
            self.assertTrue(entered.wait(2))
            current = self.get_document(document)
            status, value, _ = self.call('PUT', '/api/documents/{}/pages/1/text'.format(document['id']), {
                'version': current['pages'][0]['version'], 'text': 'Keep human edit'})
            self.assertEqual(status, 200, value)
            release.set()
            result = self.wait_document(document)
            self.assertEqual(result['pages'][0]['text'], 'Keep human edit')
            self.assertTrue(result['pages'][0]['model_text_changed'])
        entered.clear()
        release.clear()
        with patch('server.queue_worker.recognize', blocked):
            document = self.create_document('forced.png', page_count=3)
            for number in (1, 2, 3):
                self.upload(document, number)
            self.assertTrue(entered.wait(2))
            status, value, _ = self.call('POST', '/api/batches/{}/close'.format(document['batch_id']), {'force': True})
            self.assertEqual(status, 200, value)
            release.set()
            result = self.wait_document(document, ('cancelled',))
            self.assertTrue(result['editable'])



    def test_raw_length_validation_and_static_cache(self):
        for length in ['1_0', '+5', '5 ', ' 5']:
            conn = socket.create_connection(('127.0.0.1', self.server.server_port), 3)
            try:
                conn.sendall(('POST /api/auth/login HTTP/1.1\r\nHost: local\r\nX-OCR-Request: 1\r\n'
                              'Content-Type: application/json\r\nContent-Length: ' + length + '\r\n\r\nxxxxx').encode('ascii'))
                response = http.client.HTTPResponse(conn)
                response.begin()
                self.assertEqual(response.status, 400)
                response.read()
            finally:
                conn.close()
        status, _, headers = self.request('GET', '/')
        self.assertEqual(status, 200)
        self.assertIn(headers['Cache-Control'], ('no-cache', 'no-store'))
        # 带版本号的资源长期缓存，不带版本号的仍按 1 小时；等待接入队列不再是标准库默认的 5。
        self.assertEqual(self.request('GET', '/api.js?v=20261209a')[2]['Cache-Control'],
                         'public, max-age=31536000, immutable')
        self.assertEqual(self.request('GET', '/api.js')[2]['Cache-Control'], 'public, max-age=3600')
        self.assertEqual(self.server.request_queue_size, 300)
        for path in ['/../server/app.py', '/%2e%2e/server/app.py']:
            self.assertEqual(self.request('GET', path)[0], 404)


class SourceSafetyTest(unittest.TestCase):
    def test_audit_is_append_only_and_python38_syntax(self):
        import ast
        for path in Path('server').glob('*.py'):
            source = path.read_text(encoding='utf-8-sig')
            self.assertIsNone(re.search(r'\b(?:UPDATE\s+audit_log|DELETE\s+FROM\s+audit_log)\b', source, re.I), str(path))
            ast.parse(source, filename=str(path), feature_version=(3, 8))


if __name__ == '__main__':
    unittest.main()

