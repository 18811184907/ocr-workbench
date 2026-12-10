"""External job lifecycle through HTTP, using an isolated mock server."""
import base64
from concurrent.futures import ThreadPoolExecutor
import unittest
from unittest.mock import patch

import test_v2
from test_backend import PNG


class OpenJobsTest(unittest.TestCase):
    request = test_v2.V2Test.request
    login = test_v2.V2Test.login
    call = test_v2.V2Test.call

    def setUp(self):
        test_v2.V2Test.setUp(self)
        self.admin_cookie = self.login('admin')
        self.key = self.client('系统甲')
        self.page = {'data': base64.b64encode(PNG).decode(), 'mime': 'image/png'}

    def client(self, name, **limits):
        status, body, _ = self.call('POST', '/api/admin/api-clients',
                                    dict(name=name, **limits), cookie=self.admin_cookie)
        self.assertEqual(status, 200, body)
        return body['api_key']

    def v1(self, method, path, data=None, key=None, **kwargs):
        return self.request(method, '/api/v1/' + path, data, csrf=False,
                            headers={'Authorization': 'Bearer ' + (key or self.key)}, **kwargs)[:2]

    def test_json_upload_wait_lookup_and_isolation(self):
        body = dict(name='sample', external_id='CRM1', pages=[self.page, self.page])
        status, result = self.v1('POST', 'jobs', body)
        self.assertEqual(status, 200, result)
        job = result['job']
        self.assertEqual(job['category'], '图片')
        path = 'jobs/{}'.format(job['id'])
        self.assertEqual(self.v1('POST', 'jobs', body)[1]['job']['id'], job['id'])
        self.assertEqual(self.v1('GET', 'jobs?external_id=CRM1')[1]['job']['id'], job['id'])
        done = self.v1('GET', path + '?wait=4')[1]['job']
        self.assertEqual(done['status'], 'done')
        self.assertTrue(done['finished_at'])
        self.assertEqual(done['text'], '\n\n'.join(p['text'] for p in done['pages']))
        other = self.client('系统乙')
        for method, uri in [('GET', path), ('GET', 'jobs?external_id=CRM1'),
                            ('POST', path + '/cancel'), ('DELETE', path)]:
            self.assertEqual(self.v1(method, uri, key=other)[0], 404)
        self.assertEqual(self.v1('DELETE', path)[0], 200)
        self.assertEqual(self.v1('GET', path)[0], 404)
        self.assertEqual(self.server.db.one('SELECT SUM(pages) n FROM api_usage')['n'], 2)
        audit = self.server.db.query("SELECT action, detail_json FROM audit_log WHERE action LIKE 'api_job_%'")
        self.assertEqual(sorted(r['action'] for r in audit), ['api_job_create', 'api_job_delete'])
        self.assertTrue(all(done['text'] not in r['detail_json'] and self.key not in r['detail_json'] for r in audit))

    def test_raw_quota_validation_and_rotation(self):
        key = self.client('系统丙', daily_pages=2)
        for change in ({'data': '@@@'}, {'mime': 'image/jpeg'}):
            self.assertEqual(self.v1('POST', 'jobs', dict(name='bad', pages=[dict(self.page, **change)]), key)[0], 400)
        self.assertEqual(self.v1('POST', 'jobs', dict(name='bad', category='未知', pages=[self.page]), key)[0], 400)
        def raw():
            return self.v1('POST', 'jobs?name=single', key=key, mime='image/png', raw=PNG)
        first = raw()[1]['job']['id']
        db = self.server.db
        batch = db.one('SELECT batch_id FROM documents WHERE id=?', (first,))['batch_id']
        db.execute("UPDATE batches SET created_at='2000-01-01T12:00:00' WHERE id=?", (batch,))
        self.assertEqual(raw()[0], 200)
        self.assertEqual(db.one('SELECT status FROM batches WHERE id=?', (batch,))['status'], 'closed')
        self.assertEqual(self.v1('GET', 'jobs/{}'.format(first), key=key)[0], 200)
        self.assertEqual(self.v1('POST', 'jobs/{}/cancel'.format(first), key=key)[0], 200)
        self.assertEqual(raw()[0], 429)
        self.assertEqual(db.one('SELECT COUNT(*) n FROM documents')['n'], 2)

    def test_smart_without_enabled_categories_uses_image_default(self):
        status, result = self.v1('POST', 'jobs', dict(name='sample', category='智能识别', pages=[self.page]))
        self.assertEqual(status, 200, result)
        self.assertEqual(result['job']['category'], '图片')

    def test_disk_commit_failure_rolls_back_files_job_and_pages(self):
        storage = self.server.application.storage
        original = storage.commit
        def commit_first_only(temp, path):
            if list(storage.images.rglob('*.png')):
                raise OSError('fixture')
            original(temp, path)
        with patch.object(storage, 'commit', commit_first_only):
            self.assertEqual(self.v1('POST', 'jobs', dict(name='sample', pages=[self.page, self.page]))[0], 500)
        self.assertEqual(self.server.db.one('SELECT COUNT(*) n FROM documents')['n'], 0)
        self.assertEqual(self.server.db.one('SELECT SUM(pages) n FROM api_usage')['n'], 0)
        self.assertFalse(any(p.is_file() for p in storage.images.rglob('*')))

    def test_parallel_replays_quota_cancel_and_history(self):
        key = self.client('系统丁', daily_pages=1)
        db = self.server.db
        cid = db.one('SELECT id FROM api_clients WHERE name=?', ('系统丁',))['id']
        data = dict(name='mock.png', external_id='batch1', pages=[self.page])
        with patch.object(self.server.application.worker, 'enqueue'):
            with ThreadPoolExecutor(max_workers=4) as pool:
                responses = list(pool.map(lambda _: self.v1('POST', 'jobs', data, key), range(4)))
            self.assertTrue(all(status == 200 for status, _ in responses), responses)
            ids = {body['job']['id'] for _, body in responses}
            self.assertEqual(len(ids), 1)
            path = 'jobs/{}'.format(ids.pop())
            self.assertEqual(self.v1('POST', path + '/cancel', key=key)[1]['job']['status'], 'cancelled')
        listed = self.call('GET', '/api/documents?api_client_id={}'.format(cid), cookie=self.admin_cookie)[1]['items']
        self.assertEqual([item['api_client'] for item in listed], ['系统丁'])
        self.assertEqual(self.call('GET', '/api/documents?api_client_id=0', cookie=self.admin_cookie)[1]['items'], [])
        self.assertEqual(self.call('GET', '/api/documents')[1]['items'], [])
        self.assertEqual(db.one('SELECT pages FROM api_usage WHERE client_id=?', (cid,))['pages'], 1)
        self.assertEqual(db.one("SELECT COUNT(*) n FROM audit_log WHERE action='api_job_cancel'")['n'], 1)
