"""契约修订 22：按模型限制并发，满额模型的页暂存，不堵其他模型。"""
from contextlib import closing
from types import SimpleNamespace
import tempfile
import unittest
from unittest.mock import MagicMock, patch

from dbfixture import database
from server.db import now
from server.ocr_client import ServiceError
from server.queue_worker import QueueWorker


class ModelConcurrencyTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = database(self, folder.name)
        db = self.db
        db.execute("INSERT INTO users(id,username,display_name,role,password_hash,created_at) "
                   "VALUES(1,'sample','Sample','operator','unused',?)", (now(),))
        db.execute("INSERT INTO batches(id,user_id,status) VALUES(1,1,'open')")
        db.execute("INSERT INTO documents(id,batch_id,user_id,name,page_count) VALUES(1,1,1,'sample',2)")
        for page_id in (1, 2):
            db.execute("INSERT INTO pages(id,document_id,page_no,status,image_path,image_mime) "
                       "VALUES(?,1,?,'queued','sample','image/png')", (page_id, page_id))
        self.config = SimpleNamespace(max_concurrency=4, max_region_concurrency=1, max_tokens=1000,
                                      queue_wait_seconds=.3, mock=False, model='fake',
                                      active_model_id=5, model_concurrency=1)
        self.worker = QueueWorker(db, MagicMock(read=MagicMock(return_value=b'image')), self.config)

    def status(self, page_id):
        return self.db.one('SELECT status FROM pages WHERE id=?', (page_id,))['status']

    def test_full_model_parks_page_without_blocking_other_models(self):
        self.assertTrue(self.worker.model_slots.acquire(5, 1))
        with patch('server.queue_worker.recognize', return_value=('正文', 'stop', None)) as recognize:
            self.worker.process(1)
            recognize.assert_not_called()
            self.assertEqual(self.status(1), 'queued')
            self.assertEqual(list(self.worker.model_waiting[5]), [1])
            self.assertEqual(self.worker.slots.used, 0)
            self.config.active_model_id = 6  # 另一模型的页照常派发
            self.worker.process(2)
            self.assertEqual(recognize.call_count, 1)
            self.assertEqual(self.status(2), 'done')
            self.config.active_model_id = 5
            self.worker._release_model(5)  # 空出名额后暂存页回到队列
            self.assertEqual(self.worker.queue.get_nowait(), 1)
            self.assertNotIn(5, self.worker.model_waiting)
            self.worker.process(1)
            self.assertEqual(recognize.call_count, 2)
        self.assertEqual(self.status(1), 'done')
        self.assertEqual(self.worker.model_slots.used, {})

    def test_raised_limit_admits_parked_pages_on_periodic_pass(self):
        self.assertTrue(self.worker.model_slots.acquire(5, 1))
        with patch('server.queue_worker.recognize', return_value=('正文', 'stop', None)):
            self.worker.process(1)
            self.config.model_concurrency = 2
            self.worker._requeue_model_waiting()
            self.worker.process(self.worker.queue.get_nowait())
        self.assertEqual(self.status(1), 'done')
        self.assertEqual(self.worker.model_slots.used, {5: 1})

    def test_direct_calls_wait_for_model_slot_then_give_up_without_leaking(self):
        # 分类、区域识别走未预占名额的路径：先等模型名额，超时返回繁忙，不占全局名额。
        self.assertTrue(self.worker.model_slots.acquire(5, 1))
        with patch('server.queue_worker.recognize', return_value=('正文', 'stop', None)) as recognize:
            with self.assertRaises(ServiceError) as caught:
                self.worker._recognize(dict(image=''), 1, self.worker.slots, config=self.config, raw=True)
            self.assertEqual(caught.exception.code, 'BUSY')
            recognize.assert_not_called()
            self.assertEqual((self.worker.slots.used, self.worker.model_slots.used), (0, {5: 1}))
            self.worker._release_model(5)
            self.worker._recognize(dict(image=''), 1, self.worker.slots, config=self.config, raw=True)
            recognize.assert_called_once()
        self.assertEqual((self.worker.slots.used, self.worker.model_slots.used), (0, {}))

    def test_no_model_limit_means_global_only(self):
        self.config.model_concurrency = None
        for _ in range(3):
            self.assertTrue(self.worker.model_slots.acquire(5, None))
        self.assertEqual(self.worker.model_slots.used, {5: 3})


if __name__ == '__main__':
    unittest.main()
