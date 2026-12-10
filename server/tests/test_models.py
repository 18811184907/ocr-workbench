"""Revision 9 model profiles: isolated databases and localhost transports only."""
from dbfixture import database, configure, sqlite_only, MYSQL
import json
import logging
import base64
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import sqlite3
import struct
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from server.db import Database, SCHEMA
from server.model_profiles import endpoint, external, validate, ModelProfiles
from server.ocr_client import recognize, ServiceError
from server.model_probe import probe_model, sample_png
from server.runtime_settings import RuntimeSettings
from server.config import load_config
from test_backend import PNG, page
import test_v2


@contextmanager
def upstream(protocol='openai', status=200, message=None, gate=None):
    calls = []
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_POST(self):
            calls.append((self.path, dict(self.headers), json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
            if gate:
                gate[0].set()
                gate[1].wait(4)
            result = message(calls[-1][2]) if callable(message) else message  # 可按请求体返回不同结果
            if result is None:
                result = (dict(content=[dict(type='text', text='OCR '), dict(type='image'), dict(type='text', text='2026')],
                               stop_reason='max_tokens', usage=dict(input_tokens=5, output_tokens=7))
                          if protocol == 'anthropic' else
                          dict(choices=[dict(message=dict(content=[dict(type='text', text='OCR '), dict(type='image'),
                                                                  dict(type='text', text='2026')]), finish_reason='length')],
                               usage=dict(prompt_tokens=5, completion_tokens=7)))
            raw = json.dumps(result).encode('utf-8')
            self.send_response(status(calls[-1][2]) if callable(status) else status)
            self.send_header('Content-Type', 'application/json')
            self.send_header('Content-Length', str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
    server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield 'http://127.0.0.1:' + str(server.server_port), calls
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class ProfileUnitTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = database(self, folder.name)
        self.addCleanup(self.db.close)
        self.base = load_config(environ={})
        self.settings = RuntimeSettings(self.db, self.base)
        self.profiles = ModelProfiles(self.settings)

    def test_endpoints_and_internal_classification(self):
        for protocol, base, expected in [
            ('openai', 'http://ocr/v1/', 'http://ocr/v1/chat/completions'),
            ('openai', 'http://ocr/chat/completions/', 'http://ocr/chat/completions'),
            ('anthropic', 'http://ocr/', 'http://ocr/v1/messages'),
            ('anthropic', 'http://ocr/v1/', 'http://ocr/v1/messages'),
            ('anthropic', 'http://ocr/v1/messages/', 'http://ocr/v1/messages')]:
            self.assertEqual(endpoint(protocol, base), expected)
        for host in ('127.0.0.1', '10.1.2.3', '192.168.1.2', 'localhost', 'ocr', 'a.internal',
                     'a.local', 'a.lan', '[::1]', '169.254.1.2'):
            self.assertFalse(external('http://' + host))
        for host in ('api.openai.com', '8.8.8.8', 'a.internal.evil', '[2606:4700:4700::1111]'):
            self.assertTrue(external('https://' + host))
        self.settings.update({'api_url': 'http://ocr/raw/'})
        self.assertEqual(self.settings.snapshot().endpoint, 'http://ocr/raw/')

    def test_per_model_timeout_and_concurrency(self):
        # 契约修订 22：两字段可空（沿用全局），超时覆盖全局值，并发交给识别队列按模型计数。
        for field, low, high in (('timeout_seconds', 10, 1800), ('max_concurrency', 1, 128)):
            for bad in (low - 1, high + 1, '5', 2.5, True):
                with self.assertRaises(ServiceError):
                    validate({field: bad})
            for good in (low, high, None):
                self.assertEqual(validate({field: good}), {field: good})
        made = self.profiles.save(dict(name='慢模型', protocol='openai', base_url='http://slow/v1', model='slow',
                                       timeout_seconds=600, max_concurrency=2))['model']
        self.assertEqual((made['timeout_seconds'], made['max_concurrency']), (600, 2))
        snap = self.settings.snapshot(profile=self.profiles.get(made['id']))
        self.assertEqual((snap.timeout_seconds, snap.model_concurrency, snap.active_model_id), (600, 2, made['id']))
        self.profiles.save(dict(timeout_seconds=None, max_concurrency=None), model_id=made['id'])
        snap = self.settings.snapshot(profile=self.profiles.get(made['id']))
        self.assertEqual((snap.timeout_seconds, snap.model_concurrency), (self.base.timeout_seconds, None))
        # 默认模型存为隐藏的运行设置，不出现在运行参数列表里。
        self.profiles.save(dict(timeout_seconds=90, max_concurrency=3), model_id=0)
        builtin = self.profiles.get(0)
        self.assertEqual((builtin['timeout_seconds'], builtin['max_concurrency']), (90, 3))
        self.assertEqual(self.settings.snapshot().timeout_seconds, 90)
        self.assertFalse([i for i in self.settings.items() if i['key'].startswith('builtin_')])
        self.profiles.save(dict(timeout_seconds=None), model_id=0)
        self.assertEqual(self.settings.snapshot().timeout_seconds, self.base.timeout_seconds)

    def test_classify_model_marked_in_listing_and_protected_from_delete(self):
        # 契约修订 21：分类模型单独指定；-1 跟随识别模型；被分类使用的模型不能删除。
        made = self.profiles.save(dict(name='通用视觉', protocol='openai', base_url='http://vision/v1',
                                       model='vision'))['model']
        listing = self.profiles.listing()
        self.assertEqual((listing['classify_model_id'], listing['classify_locked']), (-1, False))
        self.assertEqual([i['id'] for i in listing['items'] if i['classify']], [0])
        self.settings.update({'classify_model_id': made['id']})
        listing = self.profiles.listing()
        self.assertEqual([i['id'] for i in listing['items'] if i['classify']], [made['id']])
        with self.assertRaises(ServiceError) as caught:
            self.profiles.delete(made['id'])
        self.assertEqual((caught.exception.code, caught.exception.status), ('MODEL_IN_USE', 409))
        self.settings.update({'classify_model_id': -1})
        self.assertEqual(self.profiles.delete(made['id']), dict(ok=True))
        locked = load_config(environ={'OCR_CLASSIFY_MODEL_ID': '0'})
        listing = ModelProfiles(RuntimeSettings(self.db, locked)).listing()
        self.assertEqual((listing['classify_model_id'], listing['classify_locked']), (0, True))

    def test_validation_boundaries(self):
        valid = [('name', 'a' * 50), ('model', 'm' * 100), ('prompt', 'p' * 2000),
                 ('max_tokens', 16), ('max_tokens', 65536), ('temperature', None), ('temperature', 0),
                 ('temperature', 2), ('api_key', ''), ('base_url', 'https://ocr/v1'),
                 ('protocol', 'openai'), ('protocol', 'anthropic'),
                 ('extra_headers', {'x-' + str(i): 'a' * 4096 for i in range(20)}),
                 ('extra_body', {'max_tokens': None})]
        for key, value in valid:
            with self.subTest(valid=key):
                validate({key: value})
        bad = [('name', ''), ('name', ' '), ('name', 'x' * 51), ('model', ''), ('model', 'm' * 101),
               ('prompt', ''), ('prompt', 'p' * 2001), ('max_tokens', 15), ('max_tokens', 65537),
               ('max_tokens', True), ('temperature', -1), ('temperature', 2.1), ('temperature', True),
               ('temperature', float('nan')), ('temperature', float('inf')), ('temperature', '1'),
               ('api_key', 'key\n'), ('protocol', 'other'), ('base_url', ''), ('base_url', 'ftp://ocr'),
               ('base_url', 'https://u:p@ocr'), ('base_url', 'http://ocr/#x'), ('base_url', 'http://ocr:bad'),
               ('base_url', 'http://ocr/' + 'x' * 500), ('base_url', 'http://ocr/\n'),
               ('extra_headers', []), ('extra_headers', {str(i): '' for i in range(21)}),
               ('extra_headers', {'Bad Name': 'x'}), ('extra_headers', {'X-Test': 'x\n'}),
               ('extra_headers', {'X-Test': 'x' * 4097}), ('extra_headers', {'X-Test': 1}),
               ('extra_body', []), ('extra_body', {'messages': []}), ('extra_body', {'x': 'z' * 8192}),
               ('extra_body', {'x': float('nan')}), ('unknown', '')]
        bad += [('extra_headers', {h: 'x'}) for h in ('HOST', 'Content-Length', 'Transfer-Encoding', 'Connection')]
        for key, value in bad:
            with self.subTest(invalid=key, value=str(value)[:60]), self.assertRaises(ServiceError) as caught:
                validate({key: value})
            self.assertEqual(caught.exception.details, {'field': key})

    def test_transport_both_protocols_and_body_overrides(self):
        for protocol in ('openai', 'anthropic'):
            with self.subTest(protocol=protocol), upstream(protocol) as (url, calls):
                row = self.profiles.save(dict(name=protocol, protocol=protocol, base_url=url + '/v1/', model='vision',
                                             api_key='fiction-key', temperature=None, extra_headers={'X-Custom': 'fiction-header'},
                                             extra_body={'max_tokens': None, 'max_completion_tokens': 77, 'stream': None}))['model']
                self.profiles.activate(row['id'])
                config = self.settings.snapshot()
                self.assertEqual(recognize(page(), len(PNG), config), ('OCR 2026', 'length', {'prompt_tokens': 5, 'completion_tokens': 7}))
                path, headers, body = calls[0]
                headers = {k.lower(): v for k, v in headers.items()}
                self.assertEqual(path, '/v1/messages' if protocol == 'anthropic' else '/v1/chat/completions')
                self.assertEqual(headers['x-custom'], 'fiction-header')
                self.assertNotIn('temperature', body)
                self.assertNotIn('max_tokens', body)
                self.assertNotIn('stream', body)
                self.assertEqual(body['max_completion_tokens'], 77)
                image = body['messages'][0]['content'][0]
                if protocol == 'anthropic':
                    self.assertEqual(headers['x-api-key'], 'fiction-key')
                    self.assertEqual(headers['anthropic-version'], '2023-06-01')
                    self.assertEqual(image['type'], 'image')
                    self.assertEqual(image['source']['media_type'], 'image/png')
                    self.assertEqual(base64.b64decode(image['source']['data']), PNG)
                else:
                    self.assertEqual(headers['authorization'], 'Bearer fiction-key')
                    self.assertEqual(image['image_url']['url'], page()['image'])

    def test_transport_stop_string_no_key_and_header_override(self):
        for protocol in ('openai', 'anthropic'):
            response = (dict(content=[dict(type='text', text='ok')], stop_reason='end_turn') if protocol == 'anthropic'
                        else dict(choices=[dict(message=dict(content='ok'), finish_reason='stop')]))
            with upstream(protocol, message=response) as (url, calls):
                model = self.profiles.save(dict(name=protocol, protocol=protocol, base_url=url, model='m'))['model']
                self.profiles.activate(model['id'])
                self.assertEqual(recognize(page(), len(PNG), self.settings), ('ok', 'stop', None))
                headers = {k.lower(): v for k, v in calls[0][1].items()}
                self.assertNotIn('authorization', headers)
                self.assertNotIn('x-api-key', headers)
                self.assertEqual(calls[0][2]['temperature'], 0)
                self.profiles.save({'extra_headers': {'AUTHORIZATION': 'custom'}}, model['id'])
                recognize(page(), len(PNG), self.settings)
                self.assertEqual({k.lower(): v for k, v in calls[1][1].items()}['authorization'], 'custom')

    def test_transport_bad_response_and_http_classification(self):
        for protocol in ('openai', 'anthropic'):
            with upstream(protocol, message={'invalid': True}) as (url, calls):
                model = self.profiles.save(dict(name=protocol, protocol=protocol, base_url=url, model='m'))['model']
                self.profiles.activate(model['id'])
                with self.assertRaises(ServiceError) as caught:
                    recognize(page(), len(PNG), self.settings)
                self.assertEqual(caught.exception.code, 'UPSTREAM_BAD_RESPONSE')
        for status in (401, 429, 503):
            with upstream(status=status, message={'error': {'message': 'fiction-key'}}) as (url, calls):
                self.settings.update({'api_url': url, 'api_key': 'fiction-key', 'upstream_retries': 0})
                self.profiles.activate(0)
                with self.assertRaises(ServiceError) as caught:
                    recognize(page(), len(PNG), self.settings)
                self.assertEqual(caught.exception.code, 'UPSTREAM_HTTP')
                self.assertEqual(caught.exception.retryable, status != 401)
                self.assertNotIn('fiction-key', json.dumps(caught.exception.response()))

    def test_sample_and_probe_budget_mock_real_and_secret_scrub(self):
        raw = sample_png()
        self.assertEqual(struct.unpack('!II', raw[16:24]), (200, 60))
        self.assertLess(len(raw), 2000)
        with upstream() as (url, calls):
            self.settings.update({'api_url': url})
            self.base.mock = True
            result = probe_model(self.settings)
            self.assertTrue(result['passed'])
            self.assertEqual(result['sample_text'], 'OCR 2026')
            self.assertEqual(calls[0][2]['max_tokens'], 64)
        with upstream(status=503, message={'message': 'fiction-key fiction-header ' + 'x' * 400}) as (url, calls):
            self.settings.update({'api_url': url, 'api_key': 'fiction-key'})
            config = self.settings.snapshot()
            config.extra_headers = {'X-Secret': 'fiction-header'}
            result = probe_model(config)
            self.assertEqual(len(calls), 1)
            self.assertEqual(result['http_status'], 503)
            self.assertLessEqual(len(result['upstream_message']), 300)
            self.assertNotIn('fiction-', json.dumps(result))


class MigrationTest(unittest.TestCase):
    @sqlite_only
    def test_v2_upgrade_preserves_data_and_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            conn = sqlite3.connect(str(Path(folder) / 'ocr.db'))
            for sql in SCHEMA:
                conn.execute(sql)
            conn.execute('CREATE TABLE schema_version(version INTEGER NOT NULL)')
            conn.execute('INSERT INTO schema_version VALUES(2)')
            conn.execute('CREATE TABLE favorites(user_id INTEGER,document_id INTEGER,created_at TEXT)')
            conn.execute("INSERT INTO settings VALUES('model','\"preserved\"')")
            conn.commit()
            conn.close()
            db = database(self, folder)
            try:
                self.assertEqual(db.one('SELECT version FROM schema_version')['version'], 11)
                self.assertEqual(db.one("SELECT value FROM settings WHERE `key`='model'")['value'], '"preserved"')
                self.assertIn('model_label', [r['name'] for r in db.query('PRAGMA table_info(pages)')])
                self.assertEqual(db.query('SELECT * FROM model_profiles'), [])
                db.migrate()
            finally:
                db.close()

    def test_future_schema_rejected(self):
        with tempfile.TemporaryDirectory() as folder:
            db = database(self, folder)
            db.execute('UPDATE schema_version SET version=12')
            db.close()
            with self.assertRaises(ValueError):
                database(self, folder)

    @sqlite_only
    def test_v2_migration_transaction_rollback(self):
        with tempfile.TemporaryDirectory() as folder:
            conn = sqlite3.connect(str(Path(folder) / 'ocr.db'))
            for sql in SCHEMA:
                conn.execute(sql)
            conn.execute('CREATE TABLE schema_version(version INTEGER NOT NULL)')
            conn.execute('INSERT INTO schema_version VALUES(2)')
            conn.execute('CREATE VIEW model_profiles AS SELECT id FROM users')
            conn.commit()
            conn.close()
            with self.assertRaises(sqlite3.OperationalError):
                database(self, folder)
            conn = sqlite3.connect(str(Path(folder) / 'ocr.db'))
            try:
                self.assertEqual(conn.execute('SELECT version FROM schema_version').fetchone()[0], 2)
                self.assertNotIn('model_label', [r[1] for r in conn.execute('PRAGMA table_info(pages)')])
            finally:
                conn.close()


class ModelsHTTPTest(unittest.TestCase):
    setUp = test_v2.V2Test.setUp
    request = test_v2.V2Test.request
    login = test_v2.V2Test.login
    call = test_v2.V2Test.call
    create_document = test_v2.V2Test.create_document
    get_document = test_v2.V2Test.get_document
    wait_document = test_v2.V2Test.wait_document
    upload = test_v2.V2Test.upload

    def admin_call(self, method, path='', data=None):
        if not hasattr(self, 'admin_cookie'):
            self.admin_cookie = self.login('admin')
        return self.call(method, '/api/admin/models' + path, data, cookie=self.admin_cookie)

    def create_profile(self, url='http://ocr/v1', **values):
        payload = dict(name='Fiction', protocol='openai', base_url=url, model='vision')
        payload.update(values)
        status, response, _ = self.admin_call('POST', data=payload)
        self.assertEqual(status, 200, response)
        return response['model']

    def test_routes_admin_and_builtin(self):
        self.assertEqual(self.call('GET', '/api/admin/models')[0], 403)
        status, body, _ = self.call('GET', '/api/admin/models', cookie=self.login('admin'))
        self.assertEqual(status, 200, body)
        self.assertEqual(body['items'][0]['id'], 0)
        self.assertEqual(body['active_id'], 0)

    def test_crud_conflicts_and_default_model_lock(self):
        one = self.create_profile(api_key='fiction-key', extra_headers={'X-Secret': 'fiction-header'})
        self.assertTrue(one['key_configured'])
        self.assertEqual(one['extra_header_names'], ['X-Secret'])
        self.assertEqual(self.admin_call('POST', data=dict(name='Fiction', protocol='openai', base_url='http://ocr', model='x'))[0], 409)
        self.assertEqual(self.admin_call('PUT', '/999', {'model': 'x'})[0], 404)
        self.assertEqual(self.admin_call('PUT', '/active', {'id': 999})[0], 404)
        self.assertEqual(self.admin_call('PUT', '/active', {'id': True})[0], 400)
        self.assertEqual(self.admin_call('DELETE', '/0')[0], 400)
        self.assertEqual(self.admin_call('PUT', '/0', {'name': 'other'})[0], 400)
        self.assertEqual(self.admin_call('PUT', '/active', {'id': one['id']})[0], 200)
        status, response, _ = self.admin_call('DELETE', '/' + str(one['id']))
        self.assertEqual((status, response['error']['code']), (409, 'MODEL_IN_USE'))
        status, response, _ = self.admin_call('PUT', '/' + str(one['id']), {'api_key': '', 'extra_headers': {}})
        self.assertEqual(status, 200, response)
        self.assertFalse(response['model']['key_configured'])
        self.assertEqual(response['model']['extra_header_names'], [])
        self.assertEqual(self.admin_call('PUT', '/active', {'id': 0})[0], 200)
        self.assertEqual(self.admin_call('DELETE', '/' + str(one['id']))[0], 200)
        self.assertEqual(self.admin_call('DELETE', '/' + str(one['id']))[0], 404)
        config = self.server.application.config
        config.base._env_keys = {'model'}
        listed = self.admin_call('GET')[1]['items'][0]
        self.assertIn('model', listed['locked'])
        status, response, _ = self.admin_call('PUT', '/0', {'model': 'locked'})
        self.assertEqual(status, 400)
        self.assertEqual(response['error']['details']['field'], 'model')
        config.base._env_keys = set()
        status, response, _ = self.admin_call('PUT', '/0', {'base_url': '', 'api_key': '', 'max_tokens': 16, 'prompt': 'x' * 2000})
        self.assertEqual(status, 200, response)
        self.assertFalse(response['model']['key_configured'])
        self.assertEqual(config.max_tokens, 16)

    def test_duplicate_update_validation_atomic_and_permissions(self):
        one, two = self.create_profile(), self.create_profile(name='Second')
        for method, path, data in [('GET', '', None), ('POST', '', {}), ('PUT', '/' + str(one['id']), {}),
                                    ('DELETE', '/' + str(one['id']), None), ('PUT', '/active', {'id': 0}),
                                    ('POST', '/test', {'id': 0})]:
            self.assertEqual(self.call(method, '/api/admin/models' + path, data)[0], 403)
        status, response, _ = self.admin_call('PUT', '/' + str(two['id']), {'name': one['name'], 'api_key': 'fiction-key'})
        self.assertEqual((status, response['error']['code']), (409, 'DUPLICATE_NAME'))
        status, response, _ = self.admin_call('PUT', '/' + str(two['id']), {'model': 'new', 'temperature': 3})
        self.assertEqual(status, 400)
        self.assertEqual(response['error']['details']['field'], 'temperature')
        second = self.admin_call('GET')[1]['items'][2]
        self.assertEqual((second['name'], second['model'], second['key_configured']), ('Second', 'vision', False))
        self.assertEqual(self.admin_call('POST', data={})[0], 400)

    def test_probe_id_values_empty_key_and_mock_real_request(self):
        with upstream(status=401, message={'error': {'message': 'bad fiction-key fiction-header'}}) as (url, calls):
            model = self.create_profile(url, api_key='fiction-key', extra_headers={'X-Secret': 'fiction-header'})
            # 访问日志在响应发出后才写，用常驻处理器收集并等待，避免竞态。
            records = []
            handler = logging.Handler(logging.INFO)
            handler.emit = lambda record: records.append(record.getMessage())
            logger = logging.getLogger('ocr.server')
            old_level = logger.level
            logger.setLevel(logging.INFO)
            logger.addHandler(handler)
            try:
                status, response, _ = self.admin_call('POST', '/test', {'id': model['id'], 'values': {'api_key': '', 'model': 'preview'}})
                deadline = time.monotonic() + 3
                while not records and time.monotonic() < deadline:
                    time.sleep(0.05)
            finally:
                logger.removeHandler(handler)
                logger.setLevel(old_level)
            self.assertTrue(records, 'no ocr.server log records')
            self.assertEqual(status, 200, response)
            result = response['result']
            self.assertEqual((result['passed'], result['http_status'], result['code']), (False, 401, 'UPSTREAM_HTTP'))
            self.assertIn('bad', result['upstream_message'])
            self.assertNotIn('fiction-key', json.dumps(response))
            self.assertNotIn('fiction-header', json.dumps(response))
            self.assertEqual(calls[0][2]['model'], 'preview')
            self.assertEqual(calls[0][2]['max_tokens'], 64)
            self.assertEqual({k.lower(): v for k, v in calls[0][1].items()}['authorization'], 'Bearer fiction-key')
            self.assertEqual(self.admin_call('GET')[1]['items'][1]['model'], 'vision')
            image = base64.b64decode(calls[0][2]['messages'][0]['content'][0]['image_url']['url'].split(',', 1)[1])
            self.assertEqual(struct.unpack('!II', image[16:24]), (200, 60))
            audits = self.server.db.query('SELECT * FROM audit_log')
            for secret in ('fiction-key', 'fiction-header'):
                self.assertNotIn(secret, json.dumps(audits))
                self.assertNotIn(secret, '\n'.join(records))
                self.assertNotIn(secret, json.dumps(self.admin_call('GET')[1]))
            detail = json.loads(self.server.db.one("SELECT detail_json FROM audit_log WHERE action='model_test'")['detail_json'])
            self.assertEqual(set(detail), {'id', 'passed', 'code', 'http_status'})

    def test_probe_concurrent_busy_without_db_lock_and_legacy_active(self):
        entered, release = threading.Event(), threading.Event()
        with upstream(gate=(entered, release)) as (url, calls):
            model = self.create_profile(url)
            self.admin_call('PUT', '/active', {'id': model['id']})
            results = []
            worker = threading.Thread(target=lambda: results.append(self.admin_call('POST', '/test', {'id': model['id']})))
            worker.start()
            try:
                self.assertTrue(entered.wait(2))
                self.assertEqual(self.admin_call('POST', '/test', {'id': model['id']})[0], 429)
                self.assertEqual(self.call('POST', '/api/admin/settings/test-model', {}, cookie=self.admin_cookie)[0], 429)
                self.assertEqual(self.call('GET', '/api/auth/me')[0], 200)
            finally:
                release.set()
                worker.join(5)
            self.assertTrue(results[0][1]['result']['passed'])
            response = self.call('POST', '/api/admin/settings/test-model', {}, cookie=self.admin_cookie)
            self.assertTrue(response[1]['result']['passed'], response)
            self.assertEqual(len(calls), 2)

    def test_new_probe_without_id_and_invalid_preview(self):
        with upstream() as (url, calls):
            status, response, _ = self.admin_call('POST', '/test', {'values': dict(protocol='openai', base_url=url, model='new')})
            self.assertEqual(status, 200, response)
            self.assertTrue(response['result']['passed'])
            self.assertEqual(len(self.admin_call('GET')[1]['items']), 1)
            for data in ({}, {'id': 999}, {'values': {'base_url': 'ftp://ocr', 'model': 'm'}}, {'id': '0'}, {'values': []}):
                self.assertIn(self.admin_call('POST', '/test', data)[0], (400, 404))

    def test_queue_switch_snapshot_labels_failure_and_public_fields(self):
        with upstream(message=dict(choices=[dict(message=dict(content='first'), finish_reason='stop')])) as (url1, calls1), \
                upstream('anthropic', message=dict(content=[dict(type='text', text='second')], stop_reason='end_turn')) as (url2, calls2):
            one = self.create_profile(url1, name='First')
            two = self.create_profile(url2, name='Second', protocol='anthropic')
            self.server.application.config.base.mock = False
            self.admin_call('PUT', '/active', {'id': one['id']})
            document = self.create_document(page_count=2)
            self.upload(document, 1)
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline and self.get_document(document)['pages'][0]['status'] != 'done':
                time.sleep(.02)
            self.admin_call('PUT', '/active', {'id': two['id']})
            self.upload(document, 2)
            detail = self.wait_document(document)
            # 契约修订 24：已提交材料保留提交时的模型，切换只影响之后新建的材料。
            self.assertEqual([p['text'] for p in detail['pages']], ['first', 'first'])
            self.assertEqual([p['model_label'] for p in detail['pages']], ['First · vision', 'First · vision'])
            fresh = self.create_document()
            self.upload(fresh)
            self.assertEqual(self.wait_document(fresh)['pages'][0]['text'], 'second')
            self.assertEqual((len(calls1), len(calls2)), (2, 1))
            settings = self.call('GET', '/api/auth/me')[1]['settings']
            self.assertEqual(settings['model_label'], 'Second · vision')
            self.assertNotIn(url2, json.dumps(settings))
            stats = self.call('GET', '/api/admin/stats', cookie=self.admin_cookie)[1]['model']
            self.assertEqual((stats['active_id'], stats['name'], stats['protocol'], stats['external']),
                             (two['id'], 'Second', 'anthropic', False))
        with upstream(status=401, message={'message': 'not authorized'}) as (url, calls):
            self.admin_call('PUT', '/' + str(two['id']), {'base_url': url})
            failed = self.create_document()
            self.upload(failed)
            detail = self.wait_document(failed, ('failed',))
            self.assertEqual(detail['pages'][0]['model_label'], 'Second · vision')

    def test_inflight_keeps_old_model_snapshot(self):
        entered, release = threading.Event(), threading.Event()
        with upstream(gate=(entered, release)) as (url, calls):
            model = self.create_profile(url, name='Original')
            self.admin_call('PUT', '/active', {'id': model['id']})
            self.server.application.config.base.mock = False
            document = self.create_document()
            self.upload(document)
            try:
                self.assertTrue(entered.wait(2))
                self.admin_call('PUT', '/' + str(model['id']), {'name': 'Changed', 'model': 'other'})
                self.admin_call('PUT', '/active', {'id': 0})
            finally:
                release.set()
            detail = self.wait_document(document, ('truncated',))
            self.assertEqual(detail['pages'][0]['model_label'], 'Original · vision')

    def test_mock_page_label(self):
        document = self.create_document()
        self.upload(document)
        detail = self.wait_document(document)
        self.assertEqual(detail['pages'][0]['model_label'], '模拟模式')
        self.assertEqual(self.call('GET', '/api/auth/me')[1]['settings']['model_label'], '模拟模式')
