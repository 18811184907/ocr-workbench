from contextlib import closing
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from dbfixture import database
from server.db import now
from server.ocr_client import ServiceError
from server.queue_worker import QueueWorker


class TidyWorkerTests(unittest.TestCase):
    def run_page(self, result, mock=False, saved_text=None, saved_regions=None):
        with tempfile.TemporaryDirectory() as folder, closing(database(self, folder)) as db:
            db.execute("INSERT INTO users(id,username,display_name,role,password_hash,created_at) VALUES(1,'sample','Sample','operator','unused',?)", (now(),))
            db.execute("INSERT INTO batches(id,user_id,status) VALUES(1,1,'open')")
            db.execute("INSERT INTO documents(id,batch_id,user_id,name,page_count) VALUES(1,1,1,'sample',1)")
            db.execute("INSERT INTO pages(id,document_id,page_no,status,image_path,image_mime,text,model_text) VALUES(1,1,1,'queued','sample','image/png',?,'old')", (saved_text,))
            db.execute('UPDATE pages SET regions=? WHERE id=1', (saved_regions,))
            config = SimpleNamespace(max_concurrency=1, max_region_concurrency=1,
                                     max_tokens=1000, queue_wait_seconds=1, mock=mock, model='fake')
            worker = QueueWorker(db, MagicMock(read=MagicMock(return_value=b'image')), config)
            with patch('server.queue_worker.recognize', side_effect=result if isinstance(result, Exception) else None,
                       return_value=result) as recognize:
                worker.process(1)
                recognize.assert_called_once()
            return db.one('SELECT status,finish_reason,model_text,text,regions FROM pages WHERE id=1')

    def test_grounding_in_real_and_mock_and_replacement(self):
        import json
        raw = '<|ref|>text<|/ref|><|det|>[[0,0,999,999]]<|/det|>\n```md\n正文\n```'
        for mock in (False, True):
            row = self.run_page((raw, 'stop', None), mock=mock, saved_regions='[]')
            self.assertEqual((row['model_text'], row['text']), ('正文', '正文'))
            self.assertEqual(json.loads(row['regions']), [dict(bbox=[0, 0, 1, 1], start=0, end=2)])
            row = self.run_page(('普通文本', 'stop', None), mock=mock, saved_regions='[{}]')
            self.assertIsNone(row['regions'])

    def test_empty_and_failure_clear_old_regions(self):
        for result in (('', 'stop', None), ServiceError('UPSTREAM_TIMEOUT', 'private')):
            row = self.run_page(result, saved_regions='[{}]')
            self.assertIsNone(row['regions'])

    def test_near_limit_boundary_and_missing_usage(self):
        for usage, status in (({'completion_tokens': 900}, 'truncated'),
                              ({'completion_tokens': 850}, 'truncated'),
                              ({'completion_tokens': 849}, 'done'),
                              ({'completion_tokens': 500}, 'done'), (None, 'done'), ({}, 'done'),
                              ({'completion_tokens': None}, 'done'),
                              ({'completion_tokens': '900'}, 'done')):
            with self.subTest(usage=usage):
                row = self.run_page(('正文', 'stop', usage))
                self.assertEqual(row['status'], status)
                self.assertEqual(row['finish_reason'], 'near_limit' if status == 'truncated' else 'stop')

    def test_length_still_takes_precedence(self):
        row = self.run_page(('正文', 'length', {'completion_tokens': 900}))
        self.assertEqual((row['status'], row['finish_reason']), ('truncated', 'length'))

    def test_tidied_text_is_saved_to_both_columns(self):
        row = self.run_page(('```md\n以下是识别结果：\n正文  \n```', 'stop', None))
        self.assertEqual((row['model_text'], row['text']), ('正文', '正文'))

    def test_manual_edits_stay_intact(self):
        row = self.run_page(('```md\n正文\n```', 'stop', None), saved_text='人工修改')
        self.assertEqual((row['model_text'], row['text']), ('正文', '人工修改'))

    def test_empty_after_tidy_is_empty_even_near_limit(self):
        for text in (' \t\n', '```md\n以下是识别结果：\n```'):
            row = self.run_page((text, 'stop', {'completion_tokens': 900}))
            self.assertEqual((row['status'], row['text'], row['model_text']), ('empty', '', ''))

    def test_mock_mode_is_unchanged(self):
        row = self.run_page(('  模拟  ', 'stop', {'completion_tokens': 900}), mock=True)
        self.assertEqual((row['status'], row['finish_reason'], row['text']), ('done', 'stop', '  模拟  '))

    def test_region_tidies_once_and_preserves_metadata(self):
        config = SimpleNamespace(max_concurrency=1, max_region_concurrency=1,
                                 queue_wait_seconds=1, mock=False)
        worker = QueueWorker(None, None, config)
        usage = {'completion_tokens': 900}
        with patch('server.queue_worker.recognize', return_value=('```text\n正文  \n```', 'stop', usage)):
            self.assertEqual(worker.region({}, 1), ('正文', 'stop', usage))

    def test_region_error_releases_user_and_slot(self):
        config = SimpleNamespace(max_concurrency=1, max_region_concurrency=1,
                                 queue_wait_seconds=1, mock=False)
        worker = QueueWorker(None, None, config)
        with patch('server.queue_worker.recognize', side_effect=ServiceError('UPSTREAM_TIMEOUT', 'private')):
            with self.assertRaises(ServiceError):
                worker.region({}, 1, 1)
        self.assertFalse(worker.region_users)
        self.assertEqual(worker.region_slots.used, 0)
