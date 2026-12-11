"""识别队列按提交人轮流出页，且只在有识别名额时出页（2026-12-10 压测后改）。"""
import queue
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from dbfixture import database
from server.db import now
from server.queue_worker import FairQueue, QueueWorker


class Slots:
    def __init__(self, limit):
        self.limit, self.used = limit, 0

    def acquire(self, blocking=True, timeout=None):
        if self.used < self.limit:
            self.used += 1
            return True
        return False

    def release(self):
        self.used -= 1


class FairQueueTests(unittest.TestCase):
    def test_round_robin_between_owners_keeps_order_within_owner(self):
        owners = {'A1': 'A', 'A2': 'A', 'A3': 'A', 'A4': 'A', 'B1': 'B', 'B2': 'B', 'C1': 'C'}
        fair = FairQueue(owners.get)
        for item in ['A1', 'A2', 'A3', 'A4', 'B1', 'B2', 'C1']:
            fair.put(item)
        self.assertEqual(fair.qsize(), 7)
        self.assertEqual([fair.get_nowait() for _ in range(7)], ['A1', 'B1', 'C1', 'A2', 'B2', 'A3', 'A4'])
        self.assertTrue(fair.empty())
        with self.assertRaises(queue.Empty):
            fair.get(timeout=.05)

    def test_item_stays_queued_until_a_slot_is_free(self):
        fair, slots = FairQueue(lambda item: 1), Slots(1)
        fair.put('page')
        self.assertTrue(slots.acquire())
        with self.assertRaises(queue.Empty):
            fair.get(timeout=.1, admit=slots)
        self.assertEqual(fair.qsize(), 1)
        slots.release()
        self.assertEqual(fair.get(timeout=.1, admit=slots), 'page')
        self.assertEqual(slots.used, 1)  # 名额随页交给调用方


class FairWorkerTests(unittest.TestCase):
    def test_small_job_is_not_stuck_behind_a_large_one(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        db = database(self, folder.name)
        for user_id in (1, 2):
            db.execute("INSERT INTO users(id,username,display_name,role,password_hash,created_at) "
                       "VALUES(?,?,?,'operator','unused',?)", (user_id, 'u%d' % user_id, 'U', now()))
            db.execute("INSERT INTO batches(id,user_id,status) VALUES(?,?,'open')", (user_id, user_id))
        db.execute("INSERT INTO documents(id,batch_id,user_id,name,page_count) VALUES(1,1,1,'big',5)")
        db.execute("INSERT INTO documents(id,batch_id,user_id,name,page_count) VALUES(2,2,2,'small',1)")
        for page_id in range(1, 7):
            db.execute("INSERT INTO pages(id,document_id,page_no,status,image_path,image_mime) "
                       "VALUES(?,?,?,'queued','sample','image/png')",
                       (page_id, 1 if page_id <= 5 else 2, page_id if page_id <= 5 else 1))
        config = SimpleNamespace(max_concurrency=1, max_region_concurrency=1, max_tokens=1000,
                                 queue_wait_seconds=5, mock=False, model='fake')
        worker = QueueWorker(db, MagicMock(read=MagicMock(return_value=b'image')), config)
        order, done = [], threading.Event()

        def recognize(data, size, config, mock=False):
            order.append(int(data['request_id']))
            if len(order) == 6:
                done.set()
            time.sleep(.02)
            return '正文', 'stop', None

        with patch('server.queue_worker.recognize', side_effect=recognize):
            worker.start()
            self.addCleanup(worker.stop)
            self.assertTrue(done.wait(10))
        # 大文件第 1 页先开始，第二个人的页紧接着识别，而不是排在 5 页之后。
        self.assertEqual(order[:2], [1, 6])
        self.assertEqual(sorted(order), [1, 2, 3, 4, 5, 6])


if __name__ == '__main__':
    unittest.main()
