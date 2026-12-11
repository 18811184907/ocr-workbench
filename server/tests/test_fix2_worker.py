from dbfixture import database, configure, sqlite_only, MYSQL
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import threading
import time
import unittest
from contextlib import closing
from types import SimpleNamespace
from unittest.mock import patch, MagicMock

from server.db import Database, now
from server.maintenance import clear_stale, maintenance_lock
from server.queue_worker import QueueWorker


class Fix2WorkerTests(unittest.TestCase):
    def test_terminal_database_lock_caps_wait_at_ten_seconds_without_reprocessing(self):
        worker = QueueWorker(MagicMock(), None, SimpleNamespace(max_concurrency=1, max_region_concurrency=1))
        worker.lock_failures[1] = 5
        worker._process = MagicMock()  # 工作循环拿到名额后直接调 _process
        attempts = []
        def persist(page_id):
            attempts.append(page_id)
            if len(attempts) <= 6:
                raise sqlite3.OperationalError('database is locked')
            worker.stopping.set()
        worker._fail_internal = persist
        worker.enqueue(1)
        with patch.object(worker.stopping, 'wait', return_value=False) as wait:
            worker.run()
        self.assertEqual([call.args[0] for call in wait.call_args_list], [10] * 6)
        self.assertEqual(len(attempts), 7)
        worker._process.assert_not_called()

    def test_locked_page_backs_off_then_fails_with_private_audit(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        folder = temp.name
        with closing(database(self, folder)) as db:
            db.execute("INSERT INTO users(id,username,display_name,role,password_hash,created_at) VALUES(1,'sample','Sample','operator','unused',?)", (now(),))
            db.execute("INSERT INTO batches(id,user_id,status) VALUES(1,1,'open')")
            db.execute("INSERT INTO documents(id,batch_id,user_id,name,page_count) VALUES(1,1,1,'sample',1)")
            db.execute("INSERT INTO pages(id,document_id,page_no,status) VALUES(1,1,1,'queued')")
            worker = QueueWorker(db, None, SimpleNamespace(max_concurrency=1, max_region_concurrency=1))
            calls, delays = [], []
            def broken(page_id):
                calls.append(page_id)
                if len(calls) > 5:
                    worker.stopping.set()
                raise sqlite3.OperationalError('database is locked private data')
            def wait(delay):
                delays.append(delay)
                return False
            worker._process = broken
            worker.enqueue(1)
            thread = threading.Thread(target=worker.run)
            with patch.object(worker.stopping, 'wait', side_effect=wait):
                thread.start()
                deadline = time.monotonic() + 2
                while time.monotonic() < deadline and db.one('SELECT status FROM pages')['status'] != 'failed':
                    time.sleep(.005)
                worker.stopping.set()
                thread.join(2)
            self.assertEqual(calls, [1] * 5)
            self.assertEqual(delays[:4], [.5, 1, 2, 4])
            self.assertEqual(db.one('SELECT status,error_code FROM pages'), {'status': 'failed', 'error_code': 'INTERNAL'})
            detail = db.one("SELECT detail_json FROM audit_log WHERE action='recognize_failed'")
            self.assertEqual(json.loads(detail['detail_json']), {'code': 'INTERNAL'})

    def test_owner_write_failure_rolls_back_marker(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(Path, 'write_text', side_effect=OSError('full')):
            with self.assertRaises(OSError):
                with maintenance_lock(folder):
                    pass
            self.assertFalse((Path(folder) / '.maintenance.lock').exists())

    def test_release_tolerates_invalid_owner_json(self):
        with tempfile.TemporaryDirectory() as folder:
            with maintenance_lock(folder):
                (Path(folder) / '.maintenance.lock' / 'owner.json').write_text('{', encoding='utf-8')

    def test_heartbeat_and_ten_minute_boundary(self):
        with tempfile.TemporaryDirectory() as folder:
            with patch('server.maintenance.HEARTBEAT_SECONDS', .02, create=True):
                with maintenance_lock(folder):
                    owner = Path(folder) / '.maintenance.lock' / 'owner.json'
                    old = time.time() - 700
                    os.utime(str(owner), (old, old))
                    deadline = time.monotonic() + 1
                    while owner.stat().st_mtime < old + 1 and time.monotonic() < deadline:
                        time.sleep(.01)
                    self.assertGreater(owner.stat().st_mtime, old + 1)
            marker = Path(folder) / '.maintenance.lock'
            marker.mkdir()
            owner = marker / 'owner.json'
            owner.write_text(json.dumps({'pid': os.getpid()}), encoding='utf-8')
            os.utime(str(owner), (1000, 1000))
            with patch('server.maintenance.time.time', return_value=1600):
                self.assertFalse(clear_stale(marker))
            with patch('server.maintenance.time.time', return_value=1601):
                self.assertTrue(clear_stale(marker))
