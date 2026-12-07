"""HTTP identity boundaries, accounting and admission on the shared OCR queue."""
import base64
from concurrent.futures import ThreadPoolExecutor
import threading
import time
import unittest
from unittest.mock import patch

import test_v2
from test_backend import PNG


class OpenHTTP(unittest.TestCase):
    setUp = test_v2.V2Test.setUp
    request = test_v2.V2Test.request
    login = test_v2.V2Test.login

    def client(self, **settings):
        status, body, _ = self.request('POST', '/api/admin/api-clients',
                                       dict(name='测试接口', **settings), cookie=self.login('admin'))
        self.assertEqual(status, 200, body)
        return {'Authorization': 'Bearer ' + body['api_key']}

    def test_identity_boundary(self):
        for path in ('/api/v1/categories', '/api/v1/jobs/1'):
            status, body, _ = self.request('GET', path, cookie=self.cookie)
            self.assertEqual((status, body['error']['code']), (401, 'API_KEY_INVALID'))
        headers = self.client()
        self.assertEqual(self.request('GET', '/api/auth/me', headers=headers)[0], 401)
        self.assertEqual(self.request('GET', '/api/v1/categories', headers=headers)[0], 200)

    def test_proxy_rate_and_accounting(self):
        headers = self.client(allowed_ips='192.0.2.0/24', rate_per_minute=1)
        headers['X-Forwarded-For'] = '192.0.2.1, 127.0.0.1'
        path = '/api/v1/categories'
        self.assertEqual(self.request('GET', path, headers=headers)[1]['error']['code'], 'IP_NOT_ALLOWED')
        self.config.trusted_proxy = True
        self.assertEqual(self.request('GET', path, headers=headers)[0], 200)
        status, body, response = self.request('GET', path, headers=headers)
        self.assertEqual((status, body['error']['code']), (429, 'RATE_LIMITED'))
        self.assertIn(int(response['Retry-After']), range(1, 61))
        row = self.server.application.db.one('SELECT * FROM api_usage')
        self.assertEqual((row['requests'], row['failures']), (3, 2))

    def test_inflight_and_classification(self):
        headers = self.client()
        self.request('POST', '/api/admin/categories', {'name': '合同'}, cookie=self.login('admin'))
        app = self.server.application
        original = app.worker._recognize
        entered, release = threading.Event(), threading.Event()
        def recognize(data, *args, **kwargs):
            if kwargs.get('admitted'):
                entered.set()
                release.wait(4)
            return original(data, *args, **kwargs)
        pages = [dict(mime='image/png', data=base64.b64encode(PNG).decode())] * 3
        with patch.object(app.worker, '_recognize', side_effect=recognize):
            status, body, _ = self.request('POST', '/api/v1/jobs', dict(name='cls-ask', category='智能识别',
                                           pages=pages), headers=headers, csrf=False)
            self.assertEqual(status, 200, body)
            try:
                self.assertTrue(entered.wait(3))
                time.sleep(.15)
                states = app.db.query('SELECT status FROM pages')
                self.assertEqual(sorted(p['status'] for p in states), ['queued', 'queued', 'recognizing'])
            finally:
                release.set()
            status, result, _ = self.request('GET', '/api/v1/jobs/{}?wait=5'.format(body['job']['id']), headers=headers)
        self.assertEqual(status, 200, result)
        job = result['job']
        self.assertEqual((job['status'], job['category'], job['classification']['source']), ('done', '未分类', 'fallback'))
        self.assertTrue(job['classification']['candidates'])
        self.assertEqual(job['pages'][0]['warnings'], [])  # 契约修订 26：每页带 warnings，正常页为空列表

    def test_ten_waiters_release_on_cancel(self):
        headers = self.client()
        app = self.server.application
        with patch.object(app.worker, 'enqueue'):
            status, value, _ = self.request('POST', '/api/v1/jobs?name=hold.png', headers=headers,
                                            mime='image/png', raw=PNG, csrf=False)
        self.assertEqual(status, 200, value)
        path = '/api/v1/jobs/' + str(value['job']['id'])
        def wait_job():
            return self.request('GET', path + '?wait=4', headers=headers)[1]['job']['status']
        with ThreadPoolExecutor(max_workers=10) as pool:
            futures = [pool.submit(wait_job) for _ in range(10)]
            deadline = time.monotonic() + 3
            while sum(app.v1_jobs.waiters.values()) < 10 and time.monotonic() < deadline:
                time.sleep(.02)
            self.assertEqual(sum(app.v1_jobs.waiters.values()), 10)
            self.assertEqual(wait_job(), 'queued')
            self.assertEqual(self.request('POST', path + '/cancel', headers=headers, csrf=False)[0], 200)
            self.assertEqual([f.result() for f in futures], ['cancelled'] * 10)
        self.assertEqual(app.v1_jobs.waiters, {})

    def test_new_pages_cannot_take_a_released_slot_from_a_deferred_page(self):
        headers = self.client(max_inflight_pages=1)
        app = self.server.application
        pages = [dict(mime='image/png', data=base64.b64encode(PNG).decode())] * 3
        with patch.object(app.worker, 'enqueue'):
            status, result, _ = self.request('POST', '/api/v1/jobs', dict(name='queue', pages=pages),
                                            headers=headers, csrf=False)
            self.assertEqual(status, 200, result)
            first, waiting, arrival = [r['id'] for r in app.db.query('SELECT id FROM pages ORDER BY page_no')]
            client_id = app.db.one('SELECT id FROM api_clients')['id']
            # Simulate a worker already holding a newer queue item when the first finishes.
            with app.db.lock:
                app.db.execute("UPDATE pages SET status='recognizing' WHERE id=?", (first,))
                app.worker._process(waiting)
                app.db.execute("UPDATE pages SET status='done' WHERE id=?", (first,))
                app.worker._release_deferred(client_id)
                app.worker._process(arrival)
                self.assertEqual(app.db.one('SELECT status FROM pages WHERE id=?', (arrival,))['status'], 'queued')
                app.worker._process(waiting)
                app.worker._process(arrival)
                self.assertEqual(app.db.one("SELECT COUNT(*) n FROM pages WHERE status='done'")['n'], 3)
