"""Regression coverage for configurable page limits and edit audit detail."""
import base64
import json
import threading
import time
import unittest
from unittest.mock import patch
import test_v2
from test_backend import PNG


class EdgeTest(unittest.TestCase):
    setUp = test_v2.V2Test.setUp
    request = test_v2.V2Test.request
    login = test_v2.V2Test.login
    call = test_v2.V2Test.call
    create_document = test_v2.V2Test.create_document
    get_document = test_v2.V2Test.get_document
    upload = test_v2.V2Test.upload
    wait_document = test_v2.V2Test.wait_document

    def test_unknown_trace_returns_json_404(self):
        status, value, headers = self.request('TRACE', '/api/no-route')
        self.assertEqual(status, 404, value)
        self.assertTrue(headers['Content-Type'].startswith('application/json'))
        self.assertEqual(value['error']['code'], 'NOT_FOUND')

    def test_recognition_audit_uses_current_page_number_after_reorder(self):
        entered = {number: threading.Event() for number in (1, 2)}
        release = {number: threading.Event() for number in (1, 2)}
        def blocked(data, *args, **kwargs):
            original = data['page']
            entered[original].set()
            release[original].wait(5)
            return 'Original page {}'.format(original), 'stop', None
        with patch('server.queue_worker.recognize', blocked):
            document = self.create_document(page_count=2)
            try:
                self.upload(document, 1)
                self.upload(document, 2)
                self.assertTrue(entered[1].wait(2))
                self.assertTrue(entered[2].wait(2))
                current = self.get_document(document)
                self.assertEqual([page['status'] for page in current['pages']], ['recognizing', 'recognizing'])
                status, value, _ = self.call('PUT', '/api/documents/{}/order'.format(document['id']), {
                    'version': current['version'], 'page_ids': [page['id'] for page in current['pages']][::-1]})
                self.assertEqual(status, 200, value)
                release[1].set()
                deadline = time.monotonic() + 2
                rows = []
                while time.monotonic() < deadline:
                    rows = self.server.db.query("SELECT page_no FROM audit_log WHERE document_id=? AND action='recognize_done' ORDER BY id", (document['id'],))
                    if rows:
                        break
                    time.sleep(.01)
                self.assertEqual(len(rows), 1)
                self.assertEqual(rows[0]['page_no'], 2)
                release[2].set()
                result = self.wait_document(document)
                self.assertEqual([page['text'] for page in result['pages']], ['Original page 2', 'Original page 1'])
                rows = self.server.db.query("SELECT page_no FROM audit_log WHERE document_id=? AND action='recognize_done' ORDER BY id", (document['id'],))
                self.assertEqual([row['page_no'] for row in rows], [2, 1])
            finally:
                release[1].set()
                release[2].set()

    def test_edit_replacement_counts_added_and_removed_lines(self):
        document = self.create_document()
        path = '/api/documents/{}/pages/1/text'.format(document['id'])
        status, value, _ = self.call('PUT', path, {'version': document['pages'][0]['version'], 'text': 'Old first\nOld second'})
        self.assertEqual(status, 200, value)
        page = self.get_document(document)['pages'][0]
        status, value, _ = self.call('PUT', path, {'version': page['version'], 'text': 'New first\nNew second'})
        self.assertEqual(status, 200, value)
        detail = json.loads(self.server.db.one("SELECT detail_json FROM audit_log WHERE action='text_edit' ORDER BY id DESC LIMIT 1")['detail_json'])
        self.assertEqual((detail['added_lines'], detail['removed_lines']), (2, 2))
        self.assertNotIn('New first', json.dumps(detail))

    def test_region_respects_configured_page_limit_above_100(self):
        self.config.max_pages = 101
        document = self.create_document(page_count=101)
        status, value, _ = self.call('POST', '/api/documents/{}/pages/101/region'.format(document['id']), {
            'image': 'data:image/png;base64,' + base64.b64encode(PNG).decode('ascii')})
        self.assertEqual(status, 200, value)
        self.assertTrue(value['text'])
        self.assertEqual(self.get_document(document)['pages'][100]['text'], '')


if __name__ == '__main__':
    unittest.main()
