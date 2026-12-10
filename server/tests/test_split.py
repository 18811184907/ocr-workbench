"""Split OCR contract tests using isolated fictional pages and model stubs."""
import base64
import json
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

import test_v2 as helpers
from test_backend import PNG
from server import tidy
from server.ocr_client import ServiceError


class JoinStripsTests(unittest.TestCase):
    def test_plain_and_empty(self):
        self.assertEqual(tidy.join_strips(['甲  ', '', '乙']), '甲\n\n乙')
        self.assertEqual(tidy.join_strips([]), '')
        self.assertEqual(tidy.join_strips(['```md\n正文\n```', '下文']), '正文\n\n下文')

    def test_same_header(self):
        self.assertEqual(tidy.join_strips(['| A | B |\n| --- | --- |\n| 1 | 2 |',
                                          '| A | B |\n| --- | --- |\n| 3 | 4 |']),
                         '| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |')

    def test_data_mistaken_for_header(self):
        self.assertEqual(tidy.join_strips(['| A | B |\n| --- | --- |\n| 1 | 2 |',
                                          '| 3 | 4 |\n| --- | --- |\n| 5 | 6 |']),
                         '| A | B |\n| --- | --- |\n| 1 | 2 |\n| 3 | 4 |\n| 5 | 6 |')

    def test_no_header_and_different_columns(self):
        first = '| A | B |\n| --- | --- |\n| 1 | 2 |'
        self.assertEqual(tidy.join_strips([first, '| 3 | 4 |']), first + '\n| 3 | 4 |')
        other = '| C | D | E |\n| --- | --- | --- |\n| 3 | 4 | 5 |'
        self.assertEqual(tidy.join_strips([first, other]), first + '\n\n' + other)


class SplitAPITests(unittest.TestCase):
    setUp = helpers.V2Test.setUp
    request = helpers.V2Test.request
    login = helpers.V2Test.login
    call = helpers.V2Test.call
    create_document = helpers.V2Test.create_document
    get_document = helpers.V2Test.get_document

    def prepare(self, status='truncated', text='原结果'):
        self.doc = self.create_document('long-fictional.png')
        self.path = '/api/documents/{}/pages/1/split'.format(self.doc['id'])
        self.db = self.server.db
        self.db.execute("UPDATE pages SET status=?,text=?,model_text='原结果',finish_reason='length' "
                        'WHERE document_id=?', (status, text, self.doc['id']))
        return self.get_document(self.doc)['pages'][0]

    def body(self, count=2, version=1):
        image = 'data:image/png;base64,' + base64.b64encode(PNG).decode('ascii')
        return dict(strips=[image] * count, version=version)

    def test_two_three_four_strips_and_audit(self):
        self.prepare()
        for count in (2, 3, 4):
            page = self.get_document(self.doc)['pages'][0]
            with patch('server.queue_worker.recognize', return_value=('正文', 'stop', None)) as model:
                status, result, _ = self.call('POST', self.path, self.body(count, page['version']))
            self.assertEqual(status, 200, result)
            self.assertEqual(model.call_count, count)
            self.assertEqual((result['page']['status'], result['page']['finish_reason']), ('done', 'split'))
            self.assertEqual(result['page']['text'], '\n\n'.join(['正文'] * count))
            records = self.db.query("SELECT detail_json FROM audit_log WHERE action='recognize_split' ORDER BY id")
            self.assertEqual(json.loads(records[-1]['detail_json']), {'strips': count, 'status': 'done'})

    def test_version_state_count_and_image_validation(self):
        self.prepare()
        cases = [(self.body(version=9), 409, 'CONFLICT'),
                 (self.body(1), 400, 'BAD_REQUEST'), (self.body(5), 400, 'BAD_REQUEST'),
                 (dict(strips='bad', version=1), 400, 'BAD_REQUEST'),
                 (dict(strips=['bad', 'bad'], version=1), 400, 'BAD_REQUEST'),
                 (dict(strips=['data:image/png;base64,YmFk'] * 2, version=1), 415, 'UNSUPPORTED_TYPE')]
        with patch('server.queue_worker.recognize') as model:
            for body, expected, code in cases:
                status, result, _ = self.call('POST', self.path, body)
                self.assertEqual((status, result['error']['code']), (expected, code), result)
            for state in ('queued', 'recognizing', 'waiting', 'failed', 'cancelled'):
                self.db.execute('UPDATE pages SET status=? WHERE document_id=?', (state, self.doc['id']))
                status, result, _ = self.call('POST', self.path, self.body())
                self.assertEqual((status, result['error']['code']), (409, 'BUSY'), result)
            model.assert_not_called()

    def test_failure_restores_original_state_text_and_reason(self):
        original = self.prepare(text='人工内容')
        def model(data, *args):
            if data['request_id'].endswith('1'):
                return 'partial', 'stop', None
            raise ServiceError('UPSTREAM_TIMEOUT', 'private upstream detail', 504, True)
        with patch('server.queue_worker.recognize', side_effect=model):
            status, result, _ = self.call('POST', self.path, self.body())
        self.assertEqual((status, result['error']['code']), (504, 'UPSTREAM_TIMEOUT'), result)
        self.assertNotIn('private', result['error']['message'])
        latest = self.get_document(self.doc)['pages'][0]
        for key in ('status', 'text', 'model_text', 'finish_reason', 'version'):
            self.assertEqual(latest[key], original[key], key)

    def test_manual_text_empty_and_truncation(self):
        self.prepare(text='人工内容')
        self.server.application.config.base.mock = False
        for result, expected in [(('新结果', 'stop', None), ('done', 'split')),
                                 (('新结果', 'stop', {'completion_tokens': 999999}), ('truncated', 'near_limit')),
                                 (('新结果', 'length', None), ('truncated', 'length')),
                                 (('  ', 'stop', None), ('empty', 'split'))]:
            page = self.get_document(self.doc)['pages'][0]
            with patch('server.queue_worker.recognize', return_value=result):
                status, value, _ = self.call('POST', self.path, self.body(version=page['version']))
            self.assertEqual(status, 200, value)
            self.assertEqual((value['page']['status'], value['page']['finish_reason']), expected)
            self.assertEqual(value['page']['text'], '人工内容')

    def test_same_page_busy_and_shared_slots(self):
        self.prepare()
        entered, release = threading.Event(), threading.Event()
        worker = self.server.application.worker
        def model(*args):
            entered.set()
            self.assertGreater(worker.slots.used, 0)
            self.assertEqual(worker.region_slots.used, 0)
            release.wait(3)
            return 'new', 'stop', None
        with patch('server.queue_worker.recognize', side_effect=model), ThreadPoolExecutor(1) as pool:
            future = pool.submit(self.call, 'POST', self.path, self.body())
            try:
                self.assertTrue(entered.wait(2))
                status, value, _ = self.call('POST', self.path, self.body())
                self.assertEqual((status, value['error']['code']), (409, 'BUSY'))
            finally:
                release.set()
            self.assertEqual(future.result()[0], 200)
        self.assertEqual(worker.slots.used, 0)

    def test_permissions_and_missing_page(self):
        self.prepare()
        self.server.security.create_user('other', 'Other', 'operator', self.password, must_change=False)
        other = self.login('other')
        self.assertEqual(self.call('POST', self.path, self.body(), cookie=other)[0], 404)
        admin = self.login('admin')
        self.assertEqual(self.call('POST', self.path, self.body(), cookie=admin)[0], 403)
        self.assertEqual(self.call('POST', self.path.replace('/pages/1/', '/pages/2/'), self.body())[0], 404)

    def test_each_image_size_limit(self):
        self.prepare()
        self.server.application.config.base.max_image_bytes = len(PNG) - 1
        with patch('server.queue_worker.recognize') as model:
            status, result, _ = self.call('POST', self.path, self.body())
        self.assertEqual((status, result['error']['code']), (413, 'TOO_LARGE'))
        self.assertEqual(self.get_document(self.doc)['pages'][0]['status'], 'truncated')
        model.assert_not_called()

    def test_edited_during_failure_is_not_lost(self):
        self.prepare()
        def model(*args):
            self.db.execute("UPDATE pages SET text='并发保存',version=version+1 WHERE document_id=?", (self.doc['id'],))
            raise RuntimeError('sensitive failure')
        with patch('server.queue_worker.recognize', side_effect=model):
            status, result, _ = self.call('POST', self.path, self.body())
        self.assertEqual((status, result['error']['code']), (500, 'INTERNAL'))
        page = self.get_document(self.doc)['pages'][0]
        self.assertEqual((page['status'], page['text'], page['model_text']), ('truncated', '并发保存', '原结果'))

    def test_success_clears_review_and_uses_one_config_snapshot(self):
        self.prepare(status='done')
        self.db.execute("UPDATE documents SET review_status='reviewed' WHERE id=?", (self.doc['id'],))
        snapshots = []
        def model(data, size, config, mock):
            snapshots.append(config)
            return '```md\n以下是识别结果：\n正文  \n```', 'stop', None
        with patch('server.queue_worker.recognize', side_effect=model):
            status, result, _ = self.call('POST', self.path, self.body(3))
        self.assertEqual(status, 200, result)
        self.assertTrue(all(snapshot is snapshots[0] for snapshot in snapshots))
        self.assertEqual(result['page']['text'], '正文\n\n正文\n\n正文')
        self.assertEqual(self.get_document(self.doc)['review_status'], 'pending')
