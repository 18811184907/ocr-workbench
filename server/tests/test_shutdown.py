"""Bounded shutdown for queue and synchronous region OCR requests."""
import base64
import threading
import time
import unittest
from unittest.mock import patch
import test_v2
from test_backend import PNG


class ShutdownTest(unittest.TestCase):
    setUp = test_v2.V2Test.setUp
    request = test_v2.V2Test.request
    login = test_v2.V2Test.login
    call = test_v2.V2Test.call
    create_document = test_v2.V2Test.create_document
    get_document = test_v2.V2Test.get_document
    upload = test_v2.V2Test.upload

    def region_request(self, document, output):
        output.append(self.call('POST', '/api/documents/{}/pages/1/region'.format(document['id']), {
            'image': 'data:image/png;base64,' + base64.b64encode(PNG).decode('ascii')}))

    def test_region_shutdown_waits_for_inflight_model(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(*args, **kwargs):
            entered.set()
            release.wait(4)
            return 'Completed region', 'stop', None
        with patch('server.queue_worker.recognize', blocked):
            document = self.create_document()
            output = []
            request = threading.Thread(target=self.region_request, args=(document, output))
            request.start()
            self.assertTrue(entered.wait(2))
            timer = threading.Timer(.15, release.set)
            timer.start()
            try:
                started = time.monotonic()
                self.server.worker.stop(timeout=1)
                self.assertGreaterEqual(time.monotonic() - started, .12)
                self.assertEqual(self.server.worker.active, 0)
            finally:
                release.set()
                timer.join()
                request.join(2)
            self.assertFalse(request.is_alive())
            self.assertEqual(len(output), 1)
            self.assertIn(output[0][0], (200, 503))
            if output[0][0] == 200:
                self.assertEqual(output[0][1]['text'], 'Completed region')
                self.assertEqual(self.server.db.one("SELECT COUNT(*) n FROM audit_log WHERE action='region_recognize'")['n'], 1)

    def test_region_shutdown_timeout_skips_audit_after_database_close(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(*args, **kwargs):
            entered.set()
            release.wait(4)
            return 'Late region', 'stop', None
        with patch('server.queue_worker.recognize', blocked):
            document = self.create_document()
            output = []
            request = threading.Thread(target=self.region_request, args=(document, output))
            request.start()
            self.assertTrue(entered.wait(2))
            self.server.worker.stop(timeout=.05)
            self.assertTrue(self.server.worker.closed.is_set())
            self.server.db.close()
            with patch('server.api.audit.write', side_effect=AssertionError('closed DB audit')) as audit:
                release.set()
                request.join(2)
                self.assertFalse(request.is_alive())
                audit.assert_not_called()
            self.assertEqual(output[0][0], 503)
            self.assertEqual(output[0][1]['error']['code'], 'BUSY')

    def test_worker_shutdown_grace_records_completed_result(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(*args, **kwargs):
            entered.set()
            release.wait(4)
            return 'Completed during grace', 'stop', None
        with patch('server.queue_worker.recognize', blocked):
            document = self.create_document()
            self.upload(document)
            self.assertTrue(entered.wait(2))
            timer = threading.Timer(.02, release.set)
            timer.start()
            try:
                started = time.monotonic()
                self.server.worker.stop(timeout=1)
                self.assertGreaterEqual(time.monotonic() - started, .015)
                stored = self.server.db.one('SELECT status,text FROM pages WHERE document_id=?', (document['id'],))
                self.assertEqual((stored['status'], stored['text']), ('done', 'Completed during grace'))
            finally:
                release.set()
                timer.join()
        result = self.get_document(document)
        self.assertEqual(result['pages'][0]['status'], 'done')
        self.assertEqual(result['pages'][0]['text'], 'Completed during grace')


    def test_worker_shutdown_timeout_never_writes_closed_database(self):
        entered, release = threading.Event(), threading.Event()
        def blocked(*args, **kwargs):
            entered.set()
            release.wait(4)
            return 'Late discarded output', 'stop', None
        with patch('server.queue_worker.recognize', blocked):
            document = self.create_document()
            self.upload(document)
            self.assertTrue(entered.wait(2))
            before = time.monotonic()
            self.server.worker.stop(timeout=.05)
            self.assertLess(time.monotonic() - before, .5)
            self.assertEqual(self.get_document(document)['pages'][0]['status'], 'recognizing')
            self.server.db.close()
            with patch.object(self.server.db, 'transaction', side_effect=AssertionError('closed DB write')) as transaction:
                release.set()
                for thread in self.server.worker.threads:
                    thread.join(2)
                    self.assertFalse(thread.is_alive())
                transaction.assert_not_called()

