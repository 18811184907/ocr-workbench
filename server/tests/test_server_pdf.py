"""契约修订 20：服务器拆分 PDF（pypdfium2 + Pillow，子进程拆页，边拆边识别）。"""
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

import test_v2
from server import pdf_jobs, pdf_render, pdf_split

HAS_PDF = pdf_render.available()
ORIGINAL_LAUNCH = pdf_jobs.launch_args


def make_pdf(pages=3):
    import pypdfium2 as pdfium
    document = pdfium.PdfDocument.new()
    for _ in range(pages):
        document.new_page(595, 842).close()
    buffer = io.BytesIO()
    document.save(buffer)
    document.close()
    return buffer.getvalue()


def child(code):
    """A stand-in for the split child process."""
    return lambda *args: [sys.executable, '-c', code]


@unittest.skipUnless(HAS_PDF, '缺少 pypdfium2/Pillow')
class SplitterUnit(unittest.TestCase):
    def test_encode_lowers_quality_then_shrinks(self):
        Image = pdf_render.image_module()
        noisy = Image.effect_noise((800, 1000), 120).convert('RGB')
        loose = pdf_split.encode(noisy, 10 * 1024 * 1024)
        tight = pdf_split.encode(noisy, 60 * 1024)
        self.assertLessEqual(len(tight), 60 * 1024)
        self.assertLess(len(tight), len(loose))
        with self.assertRaises(ValueError):
            pdf_split.encode(noisy, 200)

    def test_child_counts_and_splits_with_resume(self):
        with tempfile.TemporaryDirectory() as folder:
            pdf = Path(folder) / 'a.pdf'
            pdf.write_bytes(make_pdf(3))
            done = subprocess.run(pdf_jobs.launch_args('count', pdf), stdout=subprocess.PIPE, timeout=60)
            self.assertEqual(json.loads(done.stdout.decode('ascii')), dict(ok=True, page_count=3))
            out = Path(folder) / 'out'
            subprocess.run(pdf_jobs.launch_args('split', pdf, out, 1000, 500000, 2), timeout=60)
            self.assertEqual(sorted(p.name for p in out.iterdir()), ['2.jpg', '3.jpg', 'result.json'])
            self.assertTrue((out / '2.jpg').read_bytes().startswith(b'\xff\xd8\xff'))
            bad = Path(folder) / 'bad.pdf'
            bad.write_bytes(b'%PDF-1.4\nnot really a pdf')
            done = subprocess.run(pdf_jobs.launch_args('count', bad), stdout=subprocess.PIPE, timeout=60)
            self.assertEqual(json.loads(done.stdout.decode('ascii'))['error_code'], 'PDF_INVALID')


class ServerPdfHTTP(unittest.TestCase):
    setUp = test_v2.V2Test.setUp
    request = test_v2.V2Test.request
    login = test_v2.V2Test.login

    @property
    def app(self):
        return self.server.application

    def create(self, name='合同.pdf', cookie=None, **extra):
        status, body, _ = self.request('POST', '/api/documents', dict(name=name, category='合同',
                                       server_split=True, **extra), cookie=cookie or self.cookie)
        self.assertEqual(status, 200, body)
        self.assertEqual((body['document']['split_status'], body['document']['page_count']), ('uploading', 0))
        return body['document']['id']

    def upload(self, document_id, raw, cookie=None):
        return self.request('POST', '/api/documents/{}/pdf'.format(document_id), raw=raw,
                            mime='application/pdf', cookie=cookie or self.cookie)

    def wait_doc(self, document_id, predicate, seconds=20):
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            doc = self.app.db.one('SELECT * FROM documents WHERE id=?', (document_id,))
            if predicate(doc):
                return doc
            time.sleep(.1)
        self.fail('等待超时：{}'.format(doc))

    def pages(self, document_id):
        return self.app.db.query('SELECT * FROM pages WHERE document_id=? ORDER BY page_no', (document_id,))

    @unittest.skipUnless(HAS_PDF, '缺少 pypdfium2/Pillow')
    def test_web_upload_splits_and_recognizes(self):
        status, me, _ = self.request('GET', '/api/auth/me', cookie=self.cookie)
        self.assertTrue(me['settings']['capabilities']['server_pdf'])
        document_id = self.create()
        status, body, _ = self.upload(document_id, make_pdf(3))
        self.assertEqual(status, 200, body)
        self.assertEqual(body['document']['page_count'], 3)
        self.assertIn(body['document']['split_status'], ('queued', 'splitting', 'done'))
        doc = self.wait_doc(document_id, lambda d: d['split_status'] == 'done')
        self.assertEqual((doc['split_done'], doc['pdf_path']), (3, None))
        deadline = time.monotonic() + 20
        while any(p['status'] != 'done' for p in self.pages(document_id)) and time.monotonic() < deadline:
            time.sleep(.1)
        pages = self.pages(document_id)
        self.assertEqual([p['status'] for p in pages], ['done'] * 3)
        self.assertTrue(all(p['image_mime'] == 'image/jpeg' for p in pages))
        root = Path(self.config.data_dir) / 'pdf'
        self.assertEqual(list(root.iterdir()), [])
        actions = [r['action'] for r in self.app.db.query('SELECT action FROM audit_log WHERE document_id=?',
                                                           (document_id,))]
        self.assertIn('pdf_upload', actions)
        self.assertNotIn('page_upload', actions)
        status, again, _ = self.upload(document_id, make_pdf(1))
        self.assertEqual((status, again['error']['code']), (409, 'CONFLICT'))

    @unittest.skipUnless(HAS_PDF, '缺少 pypdfium2/Pillow')
    def test_pages_are_queued_while_still_splitting(self):
        seen = []
        original = self.app.worker.enqueue

        def record(page_id):
            row = self.app.db.one('SELECT d.split_done,d.page_count FROM pages p JOIN documents d '
                                  'ON d.id=p.document_id WHERE p.id=?', (page_id,))
            seen.append((row['split_done'], row['page_count']))
            original(page_id)
        with patch.object(self.app.worker, 'enqueue', side_effect=record):
            document_id = self.create()
            self.assertEqual(self.upload(document_id, make_pdf(4))[0], 200)
            self.wait_doc(document_id, lambda d: d['split_status'] == 'done')
        self.assertEqual(len(seen), 4)
        self.assertLess(seen[0][0], seen[0][1])

    @unittest.skipUnless(HAS_PDF, '缺少 pypdfium2/Pillow')
    def test_upload_validation(self):
        document_id = self.create()
        status, body, _ = self.upload(document_id, b'GIF89a not a pdf')
        self.assertEqual((status, body['error']['code']), (400, 'BAD_REQUEST'))
        status, body, _ = self.upload(document_id, b'%PDF-1.4\ngarbage')
        self.assertEqual((status, body['error']['code']), (400, 'PDF_INVALID'))
        encrypted = subprocess.CompletedProcess([], 1, stdout=b'{"ok": false, "error_code": "PDF_ENCRYPTED"}')
        with patch.object(pdf_jobs.subprocess, 'run', return_value=encrypted):
            status, body, _ = self.upload(document_id, make_pdf(1))
        self.assertEqual((status, body['error']['code']), (400, 'PDF_ENCRYPTED'))
        self.app.config.base.max_pages = 2
        status, body, _ = self.upload(document_id, make_pdf(3))
        self.assertEqual((status, body['error']['code']), (413, 'TOO_LARGE'))
        self.app.config.base.max_pages = 30
        self.app.config.base.max_pages_per_batch = 2
        status, body, _ = self.upload(document_id, make_pdf(3))
        self.assertEqual((status, body['error']['code']), (413, 'QUOTA_EXCEEDED'))
        self.app.config.base.max_pages_per_batch = 2000
        self.app.config.base.max_file_bytes = 1024 * 1024
        status, body, _ = self.upload(document_id, b'%PDF-' + b'0' * (1024 * 1024))
        self.assertEqual((status, body['error']['code']), (413, 'TOO_LARGE'))
        doc = self.app.db.one('SELECT * FROM documents WHERE id=?', (document_id,))
        self.assertEqual((doc['split_status'], doc['page_count']), ('uploading', 0))
        self.assertEqual([p.name for p in (Path(self.config.data_dir) / 'pdf').iterdir()], [])
        other = self.login('admin')
        status, body, _ = self.upload(document_id, make_pdf(1), cookie=other)
        self.assertEqual(status, 403)

    @unittest.skipUnless(HAS_PDF, '缺少 pypdfium2/Pillow')
    def test_cancel_kills_child_and_crash_marks_failed(self):
        with patch.object(pdf_jobs, 'launch_args', side_effect=lambda *a: (
                ORIGINAL_LAUNCH(*a) if a[0] == 'count'
                else [sys.executable, '-c', 'import time;time.sleep(60)'])):
            document_id = self.create()
            self.assertEqual(self.upload(document_id, make_pdf(2))[0], 200)
            self.wait_doc(document_id, lambda d: d['split_status'] == 'splitting')
            time.sleep(.3)
            with self.app.pdf.lock:
                running = self.app.pdf.running[document_id]
            status, body, _ = self.request('POST', '/api/documents/{}/cancel'.format(document_id), {},
                                           cookie=self.cookie)
            self.assertEqual(status, 200, body)
            self.wait_doc(document_id, lambda d: d['split_status'] == 'cancelled', 5)
            # 状态先记为已取消，随后才结束子进程：等它退出，不要求两者同一时刻完成（负载高时会差几百毫秒）。
            try:
                running.wait(5)
            except subprocess.TimeoutExpired:
                pass
            self.assertIsNotNone(running.poll())
        with patch.object(pdf_jobs, 'launch_args', side_effect=lambda *a: (
                ORIGINAL_LAUNCH(*a) if a[0] == 'count'
                else [sys.executable, '-c', 'import sys;sys.exit(3)'])):
            document_id = self.create()
            self.assertEqual(self.upload(document_id, make_pdf(2))[0], 200)
            doc = self.wait_doc(document_id, lambda d: d['split_status'] == 'failed')
        self.assertIn('第 1 页', doc['split_error'])
        self.assertEqual({(p['status'], p['error_code']) for p in self.pages(document_id)},
                         {('failed', 'PDF_SPLIT_FAILED')})
        self.assertTrue(self.app.db.one("SELECT 1 FROM audit_log WHERE action='pdf_split_failed' AND document_id=?",
                                        (document_id,)))
        self.assertFalse((Path(self.config.data_dir) / 'pdf' / '{}.pdf'.format(document_id)).exists())

    @unittest.skipUnless(HAS_PDF, '缺少 pypdfium2/Pillow')
    def test_timeout_and_concurrency_limit(self):
        hang = [sys.executable, '-c', 'import time;time.sleep(60)']
        with patch.object(pdf_jobs, 'launch_args', side_effect=lambda *a: (
                ORIGINAL_LAUNCH(*a) if a[0] == 'count' else hang)):
            with patch.object(pdf_jobs.PdfSplitter, 'timeout_for', staticmethod(lambda pages: 1.5)):
                first, second = self.create('一.pdf'), self.create('二.pdf')
                self.assertEqual(self.upload(first, make_pdf(1))[0], 200)
                self.assertEqual(self.upload(second, make_pdf(1))[0], 200)
                self.wait_doc(first, lambda d: d['split_status'] == 'splitting')
                time.sleep(.5)
                self.assertEqual(self.app.db.one('SELECT split_status FROM documents WHERE id=?', (second,))
                                 ['split_status'], 'queued')
                doc = self.wait_doc(first, lambda d: d['split_status'] == 'failed', 10)
                self.assertIn('超时', doc['split_error'])
                self.wait_doc(second, lambda d: d['split_status'] == 'failed', 10)

    @unittest.skipUnless(HAS_PDF, '缺少 pypdfium2/Pillow')
    def test_restart_resumes_after_split_done(self):
        document_id = self.create()
        self.app.pdf.stop(2)  # 只收文件、不拆分
        self.assertEqual(self.upload(document_id, make_pdf(3))[0], 200)
        root = Path(self.config.data_dir) / 'pdf'
        self.assertTrue((root / '{}.pdf'.format(document_id)).exists())
        # 模拟上次运行拆到第 1 页后服务停止。
        self.app.db.execute("UPDATE documents SET split_status='splitting',split_done=1 WHERE id=?", (document_id,))
        self.app.db.execute("UPDATE pages SET status='done',text='已识别',model_text='已识别' "
                            "WHERE document_id=? AND page_no=1", (document_id,))
        splitter = pdf_jobs.PdfSplitter(self.app)
        self.app.pdf = splitter
        splitter.start()
        self.addCleanup(splitter.stop, 2)
        self.wait_doc(document_id, lambda d: d['split_status'] == 'done')
        pages = self.pages(document_id)
        self.assertEqual(pages[0]['text'], '已识别')
        self.assertIsNone(pages[0]['image_path'])
        self.assertTrue(all(p['image_path'] for p in pages[1:]))

    def test_unavailable_falls_back(self):
        with patch.object(pdf_render, 'available', return_value=False):
            status, me, _ = self.request('GET', '/api/auth/me', cookie=self.cookie)
            self.assertFalse(me['settings']['capabilities']['server_pdf'])
            status, body, _ = self.request('POST', '/api/documents', dict(name='a.pdf', server_split=True),
                                           cookie=self.cookie)
            self.assertEqual((status, body['error']['code']), (400, 'PDF_NOT_SUPPORTED'))
            status, body, _ = self.request('POST', '/api/documents', dict(name='a.pdf', page_count=2),
                                           cookie=self.cookie)
            self.assertEqual(status, 200, body)
            self.assertIsNone(body['document']['split_status'])
            headers = self.api_client()
            status, body, _ = self.request('POST', '/api/v1/jobs?name=a.pdf', raw=b'%PDF-1.4\n', csrf=False,
                                           mime='application/pdf', headers=headers)
            self.assertEqual((status, body['error']['code']), (400, 'PDF_NOT_SUPPORTED'))
        self.assertEqual(list((Path(self.config.data_dir) / 'pdf').iterdir()), [])

    def api_client(self, **settings):
        status, body, _ = self.request('POST', '/api/admin/api-clients', dict(name='测试接口', **settings),
                                       cookie=self.login('admin'))
        self.assertEqual(status, 200, body)
        return {'Authorization': 'Bearer ' + body['api_key']}

    @unittest.skipUnless(HAS_PDF, '缺少 pypdfium2/Pillow')
    def test_open_api_pdf(self):
        headers = self.api_client(daily_pages=5)
        status, body, _ = self.request('POST', '/api/v1/jobs?name=c.pdf&external_id=PDF-1', raw=make_pdf(3),
                                       csrf=False, mime='application/pdf', headers=headers)
        self.assertEqual(status, 200, body)
        job = body['job']
        self.assertEqual(len(job['pages']), 3)
        self.assertIn(job['status'], ('splitting', 'queued', 'running', 'done'))
        status, again, _ = self.request('POST', '/api/v1/jobs?name=c.pdf&external_id=PDF-1', raw=make_pdf(3),
                                        csrf=False, mime='application/pdf', headers=headers)
        self.assertEqual(again['job']['id'], job['id'])
        status, result, _ = self.request('GET', '/api/v1/jobs/{}?wait=20'.format(job['id']), headers=headers)
        self.assertEqual(result['job']['status'], 'done', result)
        self.assertIsNotNone(result['job']['finished_at'])
        status, body, _ = self.request('POST', '/api/v1/jobs?name=d.pdf', raw=make_pdf(3), csrf=False,
                                       mime='application/pdf', headers=headers)
        self.assertEqual((status, body['error']['code']), (429, 'RATE_LIMITED'))
        status, body, _ = self.request('POST', '/api/v1/jobs', dict(name='e', pages=[dict(mime='application/pdf',
                                       data='JVBERi0=')]), csrf=False, headers=headers)
        self.assertEqual(status, 400)
        self.assertIn('application/pdf', body['error']['message'])
        self.assertEqual(self.app.db.one('SELECT pages FROM api_usage')['pages'], 3)

    def test_job_status_reports_splitting(self):
        from server.api_v1 import status_of
        for state in ('uploading', 'queued', 'splitting'):
            self.assertEqual(status_of(dict(split_status=state, category_status='routed'), []), 'splitting')
        self.assertEqual(status_of(dict(split_status='done', category_status='routed'), [dict(status='done')]),
                         'done')



if __name__ == '__main__':
    unittest.main()
