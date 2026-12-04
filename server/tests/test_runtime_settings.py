"""Runtime settings contract, using fictional secrets and isolated storage."""
from dbfixture import database, configure, sqlite_only, MYSQL
import json
import tempfile
import unittest
import threading
import time
import io
from contextlib import redirect_stdout
from unittest.mock import patch
from pathlib import Path

from server.config import load_config
from server.db import Database
from server.ocr_client import ServiceError
from server.ocr_client import recognize
from server.security import Security
from server.queue_worker import QueueWorker
from server.storage import Storage
import test_v2
import test_backend
from test_backend import PNG, page


class RuntimeSettingsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / 'config.json'
        self.path.write_text(json.dumps({'max_tokens': 1024}), encoding='utf-8')
        self.db = database(self, self.temp.name)
        self.addCleanup(self.db.close)

    def settings(self, env=None):
        from server.runtime_settings import RuntimeSettings
        return RuntimeSettings(self.db, load_config(self.path, environ=env or {}))

    def test_four_layers_reset_and_secret_metadata(self):
        settings = self.settings()
        self.assertEqual(settings.max_tokens, 1024)
        self.assertEqual(settings.max_pages, 500)
        settings.update({'max_tokens': 2048, 'api_key': 'fictional-secret'})
        self.assertEqual(settings.max_tokens, 2048)
        self.assertNotIn('fictional-secret', json.dumps(settings.items()))
        settings.update({}, ['max_tokens'])
        self.assertEqual(settings.max_tokens, 1024)
        locked = self.settings({'OCR_MAX_TOKENS': '3072'})
        self.assertEqual(locked.max_tokens, 3072)
        with self.assertRaises(ServiceError):
            locked.update({'max_tokens': 4096})

    def test_atomic_validation_and_url_credentials(self):
        settings = self.settings()
        for values in ({'max_tokens': 2048, 'max_pages': 0},
                       {'api_url': 'http://user:pass@localhost/a'},
                       {'password_require_mix': 1}, {'unknown': 2}):
            with self.assertRaises(ServiceError) as caught:
                settings.update(values)
            self.assertIn('key', caught.exception.response()['error']['details'])
            self.assertEqual(settings.max_tokens, 1024)
        self.assertIsNone(self.db.one("SELECT * FROM settings WHERE `key`='max_tokens'"))

    def test_metadata_sources_and_numeric_boundaries(self):
        settings = self.settings()
        sources = {item['key']: item['source'] for item in settings.items()}
        self.assertEqual(sources['max_tokens'], 'file')
        self.assertEqual(sources['max_pages'], 'default')
        for key, value in [('max_tokens', 15), ('max_tokens', 65537), ('max_pages', True),
                           ('timeout_seconds', 9), ('max_concurrency', 129), ('api_key', '\n'),
                           ('api_url', 'ftp://localhost'), ('api_url', 'https://localhost/' + 'x' * 500)]:
            with self.subTest(key=key, value=value), self.assertRaises(ServiceError):
                settings.update({key: value})
        settings.update({'max_tokens': 256, 'upstream_retries': 0, 'password_require_mix': False})
        self.assertEqual({i['key']: i['source'] for i in settings.items()}['max_tokens'], 'ui')

    def test_password_policy_and_temporary_passwords(self):
        settings = self.settings()
        security = Security(self.db, settings)
        settings.update({'password_min_length': 6, 'password_require_mix': False})
        user, _ = security.create_user('fiction', 'Fiction', 'operator', '123456', False)
        token, full = security.login('fiction', '123456')
        security.change_password(full, token, '123456', '654321')
        settings.update({}, ['password_min_length', 'password_require_mix'])
        with self.assertRaises(ServiceError):
            security.create_user('rejected', 'Fiction', 'operator', '123456')
        settings.update({'password_min_length': 64})
        created, temporary = security.create_user('generated', 'Fiction', 'operator')
        self.assertEqual(len(temporary), 64)
        self.assertEqual(len(security.reset_password(created['id'])), 64)

    def test_real_request_uses_new_tokens_and_active_snapshot_stays_old(self):
        settings = self.settings()
        with test_backend.BackendTest().upstream() as (url, calls):
            settings.update({'api_url': url, 'api_key': 'fictional-secret'})
            active = settings.snapshot()
            settings.update({'max_tokens': 8192})
            recognize(page(), len(PNG), active)
            recognize(page(), len(PNG), settings)
        self.assertEqual([c[1]['max_tokens'] for c in calls], [1024, 8192])
        self.assertNotIn('fictional-secret', json.dumps(self.db.query('SELECT * FROM audit_log')))

    def test_update_rolls_back_on_database_failure_and_outer_rollback(self):
        settings = self.settings()
        original = self.db.execute
        def fail_second(sql, args=()):
            if args and args[0] == 'max_pages':
                raise RuntimeError('controlled write failure')
            return original(sql, args)
        with patch.object(self.db, 'execute', side_effect=fail_second), self.assertRaises(RuntimeError):
            settings.update({'max_tokens': 2048, 'max_pages': 10})
        self.assertEqual(settings.max_tokens, 1024)
        with self.assertRaises(RuntimeError):
            with self.db.transaction():
                settings.update({'max_tokens': 3072})
                self.assertEqual(settings.max_tokens, 3072)
                raise RuntimeError('controlled outer rollback')
        self.assertEqual(settings.max_tokens, 1024)

    def test_concurrency_lowering_does_not_admit_until_below_new_limit(self):
        settings = self.settings()
        worker = QueueWorker(self.db, Storage(self.temp.name), settings)
        releases = [threading.Event() for _ in range(4)]
        entered = [threading.Event() for _ in range(4)]
        active, maximum = [0], [0]
        lock = threading.Lock()
        def controlled(data, *args):
            number = data['number']
            with lock:
                active[0] += 1
                maximum[0] = max(maximum[0], active[0])
            entered[number].set()
            releases[number].wait(5)
            with lock:
                active[0] -= 1
            return 'result', 'stop', None
        threads = []
        with patch('server.queue_worker.recognize', side_effect=controlled):
            try:
                for number in range(2):
                    thread = threading.Thread(target=worker._recognize,
                                              args=({'number': number}, 1, worker.slots))
                    thread.start()
                    threads.append(thread)
                self.assertTrue(entered[0].wait(2) and entered[1].wait(2))
                settings.update({'max_concurrency': 1})
                for number in range(2, 4):
                    thread = threading.Thread(target=worker._recognize,
                                              args=({'number': number}, 1, worker.slots))
                    thread.start()
                    threads.append(thread)
                releases[0].set()
                self.assertFalse(entered[2].wait(.15) or entered[3].is_set())
                releases[1].set()
                deadline = time.monotonic() + 2
                while not (entered[2].is_set() or entered[3].is_set()) and time.monotonic() < deadline:
                    time.sleep(.01)
                self.assertEqual(sum(e.is_set() for e in entered[2:]), 1)
                self.assertEqual(active[0], 1)
            finally:
                for release in releases:
                    release.set()
                for thread in threads:
                    thread.join(3)
        self.assertEqual(maximum[0], 2)

    def test_region_limit_changes_and_environment_alias_lock(self):
        settings = self.settings({'OCR_TIMEOUT': '42'})
        with self.assertRaises(ServiceError):
            settings.update({}, ['timeout_seconds'])
        worker = QueueWorker(self.db, Storage(self.temp.name), settings)
        self.assertTrue(worker.region_slots.acquire(False))
        self.assertFalse(worker.region_slots.acquire(False))
        settings.update({'max_region_concurrency': 2})
        self.assertTrue(worker.region_slots.acquire(False))
        settings.update({'max_region_concurrency': 1})
        worker.region_slots.release()
        self.assertFalse(worker.region_slots.acquire(False))
        worker.region_slots.release()
        self.assertTrue(worker.region_slots.acquire(False))
        worker.region_slots.release()

    def test_secret_reset_uses_file_and_env_metadata_never_echoes(self):
        self.path.write_text(json.dumps({'api_key': 'fictional-file-key'}), encoding='utf-8')
        settings = self.settings()
        settings.update({'api_key': 'fictional-ui-key'})
        settings.update({}, ['api_key'])
        self.assertEqual(settings.api_key, 'fictional-file-key')
        locked = self.settings({'OCR_API_KEY': 'fictional-env-key'})
        self.assertEqual(locked.api_key, 'fictional-env-key')
        item = next(i for i in locked.items() if i['key'] == 'api_key')
        self.assertEqual((item['value'], item['source'], item['editable']), (None, 'env', False))
        self.assertNotIn('fictional-', json.dumps(locked.items()))
        with self.assertRaises(ServiceError):
            locked.update({}, ['api_key'])

    def test_manage_init_and_check_use_saved_policy_and_model(self):
        from server import manage
        settings = self.settings()
        settings.update({'password_min_length': 6, 'password_require_mix': False,
                         'api_url': 'http://fictional.invalid/model', 'model': 'saved-model'})
        config = load_config(self.path, environ={})
        config.data_dir = self.temp.name
        configure(self, config)
        with patch.object(manage, 'load_config', return_value=config), \
                patch.object(manage, 'read_password_stdin', return_value='123456'), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(manage.main(['init', '--admin-username', 'root', '--password-stdin']), 0)
        self.assertIsNotNone(self.db.one("SELECT * FROM users WHERE username='root'"))
        with patch.object(manage, 'recognize', return_value=('probe', 'stop', None)) as transport, \
                redirect_stdout(io.StringIO()):
            self.assertEqual(manage.check(config), 0)
        probe = transport.call_args[0][2]
        self.assertEqual((probe.model, probe.max_tokens, probe.upstream_retries), ('saved-model', 64, 0))
        self.assertLessEqual(probe.timeout_seconds, 15)

    def test_retention_and_session_use_environment_over_ui(self):
        from server.retention import purge
        from datetime import datetime, timedelta
        settings = self.settings({'OCR_IMAGE_RETENTION_DAYS': '365', 'OCR_SESSION_IDLE_MINUTES': '60'})
        self.db.upsert('settings', ['key', 'value'], ['image_retention_days', '1'], ['key'])
        self.db.upsert('settings', ['key', 'value'], ['session_idle_minutes', '5'], ['key'])
        security = Security(self.db, settings)
        user, _ = security.create_user('fiction', 'Fiction', 'operator', 'Fiction123', False)
        token, _ = security.login('fiction', 'Fiction123')
        old = (datetime.now().astimezone() - timedelta(minutes=10)).isoformat()
        self.db.execute('UPDATE sessions SET last_seen=?', (old,))
        self.assertEqual(security.authenticate(token)['id'], user['id'])
        self.assertEqual(settings.image_retention_days, 365)
        self.assertEqual(purge(self.db, Storage(self.temp.name), settings), 0)


class RuntimeHTTPTest(unittest.TestCase):
    setUp = test_v2.V2Test.setUp
    request = test_v2.V2Test.request
    login = test_v2.V2Test.login
    call = test_v2.V2Test.call
    create_document = test_v2.V2Test.create_document
    upload_status = test_v2.V2Test.upload_status

    def save(self, values=None, reset=None):
        return self.call('PUT', '/api/admin/settings',
                         dict(values=values or {}, reset=reset or []), cookie=self.admin_cookie)

    def test_settings_http_limits_audit_and_logs(self):
        self.admin_cookie = self.login('admin')
        secret = 'fictional-runtime-secret'
        with self.assertLogs('ocr.server', level='INFO') as logs:
            status, response, _ = self.save({'api_key': secret, 'max_pages': 1, 'model': 'fictional-model',
                                          'pdf_long_edge': 1500, 'image_long_edge': 1800})
            self.assertEqual(status, 200, response)
            self.call('GET', '/' + secret)
        self.assertNotIn(secret, '\n'.join(logs.output))
        self.assertNotIn(secret, json.dumps(response))
        item = next(i for i in response['settings']['items'] if i['key'] == 'api_key')
        self.assertIsNone(item['value'])
        self.assertTrue(item['configured'])
        status, response, _ = self.call('POST', '/api/documents', {'name': 'too-many', 'page_count': 2})
        self.assertEqual(status, 413, response)
        before = self.server.application.config.max_pages
        status, response, _ = self.save({'max_pages': 2, 'max_tokens': 0})
        self.assertEqual(status, 400, response)
        self.assertEqual(response['error']['details']['key'], 'max_tokens')
        self.assertEqual(self.server.application.config.max_pages, before)
        limits = self.call('GET', '/api/auth/me')[1]['settings']['limits']
        self.assertEqual((limits['max_pages'], limits['pdf_long_edge'], limits['image_long_edge']), (1, 1500, 1800))
        self.assertEqual(limits['password_min_length'], 8)
        self.assertTrue(limits['password_require_mix'])
        stats = self.call('GET', '/api/admin/stats', cookie=self.admin_cookie)[1]
        self.assertEqual(stats['model']['model'], 'fictional-model')
        audits = self.server.db.query("SELECT detail_json FROM audit_log WHERE action='settings_update'")
        self.assertNotIn(secret, json.dumps(audits))
        detail = json.loads(audits[0]['detail_json'])
        key_change = next(c for c in detail['changes'] if c['key'] == 'api_key')
        self.assertEqual((key_change['old'], key_change['new']), ('***', '***'))
        self.assertEqual(self.save(reset=['api_key'])[0], 200)
        self.assertFalse(self.server.application.config.api_key)

    def test_test_model_busy_mock_preview_and_audit(self):
        admin = self.login('admin')
        path = '/api/admin/settings/test-model'
        self.assertEqual(self.call('POST', path, {})[0], 403)
        entered, release = threading.Event(), threading.Event()
        results = []
        def blocked(config):
            entered.set()
            release.wait(4)
            self.assertEqual(config.model, 'preview-only')
            return {'passed': True, 'latency_ms': 1}
        with patch('server.admin_api.probe_model', side_effect=blocked):
            thread = threading.Thread(target=lambda: results.append(self.call(
                'POST', path, {'values': {'model': 'preview-only'}}, cookie=admin)))
            thread.start()
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(self.call('POST', path, {}, cookie=admin)[0], 429)
                # A model probe never holds the shared database transaction.
                self.assertEqual(self.call('GET', '/api/auth/me')[0], 200)
            finally:
                release.set()
                thread.join(4)
        self.assertEqual(results[0][0], 200)
        self.assertNotEqual(self.server.application.config.model, 'preview-only')
        response = self.call('POST', path, {}, cookie=admin)
        self.assertEqual(response[0], 200)
        self.assertFalse(response[1]['result']['passed'])
        self.assertEqual(response[1]['result']['code'], 'NOT_CONFIGURED')
        row = self.server.db.one("SELECT detail_json FROM audit_log WHERE action='settings_test_model' ORDER BY id DESC")
        self.assertEqual(json.loads(row['detail_json']), {'passed': False, 'code': 'NOT_CONFIGURED'})

    def test_upload_body_and_file_limits_change_immediately(self):
        self.admin_cookie = self.login('admin')
        self.assertEqual(self.save({'max_image_bytes': 2 * 1048576, 'max_file_bytes': 1048576})[0], 200)
        document = self.create_document()
        path = '/api/documents/{}/pages/1/image'.format(document['id'])
        raw = PNG + b'x' * 1048576
        self.assertEqual(self.call('PUT', path, raw=raw, mime='image/png')[0], 413)
        self.assertEqual(self.save({'max_file_bytes': 3 * 1048576, 'max_image_bytes': 1048576})[0], 200)
        self.assertEqual(self.call('PUT', path, raw=raw, mime='image/png')[0], 413)
