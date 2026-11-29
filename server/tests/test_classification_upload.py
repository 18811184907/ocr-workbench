"""Classification guards at HTTP entry points, including stale upload forms."""
import unittest

import test_v2


class ClassificationUploadTest(unittest.TestCase):
    setUp = test_v2.V2Test.setUp
    request = test_v2.V2Test.request
    login = test_v2.V2Test.login
    call = test_v2.V2Test.call
    upload = test_v2.V2Test.upload

    def create(self, **fields):
        data = dict(name='sample.pdf', page_count=2, category='智能识别')
        data.update(fields)
        return self.call('POST', '/api/documents', data)[:2]

    def test_disabled_or_empty_list_preserves_caller_category(self):
        settings = self.call('GET', '/api/auth/me')[1]['settings']
        self.assertIs(settings['classify_enabled'], True)
        self.assertEqual(settings['classify_threshold'], 80)
        for fields, expected in (({}, '未分类'), ({'file_category': 'PDF 文档'}, 'PDF 文档')):
            status, body = self.create(**fields)
            self.assertEqual(status, 200, body)
            doc = body['document']
            self.assertEqual((doc['category'], doc['classification']['status']), (expected, 'routed'))
        admin = self.login('admin')
        self.call('POST', '/api/admin/categories', {'name': '样张'}, cookie=admin)
        status, body, _ = self.call('PUT', '/api/admin/settings',
                                    {'values': {'classify_enabled': False}}, cookie=admin)
        self.assertEqual(status, 200, body)
        self.assertEqual(self.create()[1]['document']['classification']['status'], 'routed')

    def test_note_validation_and_nonrouted_recognition(self):
        admin = self.login('admin')
        self.call('POST', '/api/admin/categories', {'name': '样张'}, cookie=admin)
        for invalid in (None, False, '字' * 201):
            self.assertEqual(self.create(note=invalid)[0], 400)
        status, body = self.create(note='  参考  ')
        self.assertEqual(status, 200, body)
        doc = body['document']
        self.assertEqual(doc['classification']['status'], 'classifying')
        stored = self.server.db.one('SELECT user_note FROM documents WHERE id=?', (doc['id'],))
        self.assertEqual(stored['user_note'], '参考')
        path = '/api/documents/{}'.format(doc['id'])
        for suffix, data in (('/recognize', {'scope': 'all'}), ('/pages/1/retry', {}),
                             ('/pages/1/region', {}), ('/pages/1/split', {})):
            self.assertEqual(self.call('POST', path + suffix, data)[0], 409)

    def test_cancel_and_retry_without_bypassing_classification(self):
        self.call('POST', '/api/admin/categories', {'name': '样张'}, cookie=self.login('admin'))
        doc = self.create()[1]['document']
        self.upload(doc, 2)
        path = '/api/documents/{}'.format(doc['id'])
        self.assertEqual(self.call('POST', path + '/cancel', {})[0], 200)
        for n in (1, 2):
            status, body, _ = self.call('POST', path + '/pages/{}/retry'.format(n), {})
            self.assertEqual(status, 200, body)
            self.assertEqual(body['page']['status'], 'waiting')
        self.assertEqual(self.server.db.one('SELECT SUM(attempts) n FROM pages')['n'], 0)
