import json
import os
from pathlib import Path
import tempfile
import time
import unittest
from datetime import datetime
from unittest.mock import patch, MagicMock

from server.maintenance import maintenance_lock, pid_exists
from server.queue_worker import QueueWorker
from server.ocr_client import ServiceError
from types import SimpleNamespace


class MaintenanceTests(unittest.TestCase):
    def test_real_pid_and_invalid_ownership(self):
        self.assertTrue(pid_exists(os.getpid()))
        self.assertTrue(pid_exists(None))

    def test_exact_ten_minute_heartbeat_boundary_still_blocks(self):
        with tempfile.TemporaryDirectory() as folder:
            marker = Path(folder) / '.maintenance.lock'
            marker.mkdir()
            (marker / 'owner.json').write_text(json.dumps({'pid': os.getpid(), 'time': 1000}), encoding='utf-8')
            os.utime(str(marker / 'owner.json'), (1000, 1000))
            with patch('server.maintenance.time.time', return_value=1600):
                with maintenance_lock(folder) as acquired:
                    self.assertFalse(acquired)

    def test_old_owner_does_not_release_replacement_in_same_process(self):
        with tempfile.TemporaryDirectory() as folder:
            with maintenance_lock(folder):
                marker = Path(folder) / '.maintenance.lock' / 'owner.json'
                owner = json.loads(marker.read_text(encoding='utf-8'))
                owner['token'] = 'replacement'
                marker.write_text(json.dumps(owner), encoding='utf-8')
            self.assertTrue(marker.exists())

    def test_live_lock_blocks_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as folder:
            with maintenance_lock(folder) as first:
                self.assertTrue(first)
                with maintenance_lock(folder) as second:
                    self.assertFalse(second)
            self.assertFalse((Path(folder) / '.maintenance.lock').exists())

    def test_stale_age_and_dead_pid_are_recovered_with_warning(self):
        for age, dead in [(601, False), (0, True)]:
            with self.subTest(age=age, dead=dead), tempfile.TemporaryDirectory() as folder:
                marker = Path(folder) / '.maintenance.lock'
                marker.mkdir()
                (marker / 'owner.json').write_text(json.dumps({'pid': os.getpid(), 'time': time.time()-age}), encoding='utf-8')
                heartbeat = time.time() - age
                os.utime(str(marker / 'owner.json'), (heartbeat, heartbeat))
                with patch('server.maintenance.pid_exists', return_value=not dead, create=True), self.assertLogs('ocr.maintenance', 'WARNING'):
                    with maintenance_lock(folder) as acquired:
                        self.assertTrue(acquired)

    def test_recent_empty_marker_is_not_stolen(self):
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / '.maintenance.lock').mkdir()
            with maintenance_lock(folder) as acquired:
                self.assertFalse(acquired)


class WorkerErrorTests(unittest.TestCase):
    def worker(self):
        return QueueWorker(MagicMock(), None, SimpleNamespace(max_concurrency=1, max_region_concurrency=1,
                           queue_wait_seconds=1, mock=True))

    def test_unexpected_worker_error_has_time(self):
        worker = self.worker()
        def broken(page_id):
            worker.stopping.set()
            raise RuntimeError('private')
        worker._process = broken  # 工作循环拿到名额后直接调 _process
        worker.enqueue(1)
        with self.assertLogs('ocr.worker', 'ERROR'):
            worker.run()
        self.assertEqual(set(worker.last_error), {'code', 'time'})
        self.assertEqual(worker.last_error['code'], 'INTERNAL')
        self.assertIsNotNone(datetime.fromisoformat(worker.last_error['time']).tzinfo)

    def test_finish_failure_has_time_and_success_clears_error(self):
        worker = self.worker()
        current = dict(status='recognizing', attempts=1, text='', model_text='', page_no=1)
        worker.db.one.side_effect = [current, {}, current, {}]
        page = dict(document_id=1, user_id=1, batch_id=1)
        with patch('server.queue_worker.audit.write'):
            worker.finish(1, page, 1, time.monotonic(), ServiceError('INTERNAL', 'private', 500), None, None, None)
            self.assertEqual(set(worker.last_error), {'code', 'time'})
            self.assertIsNotNone(datetime.fromisoformat(worker.last_error['time']).tzinfo)
            worker.finish(1, page, 1, time.monotonic(), None, 'text', 'stop', 'done')
        self.assertIsNone(worker.last_error)

    def test_upstream_error_has_local_iso_time(self):
        worker = QueueWorker(None, None, SimpleNamespace(max_concurrency=1, max_region_concurrency=1,
                             queue_wait_seconds=1, mock=True))
        with patch('server.queue_worker.recognize', side_effect=ServiceError('UPSTREAM_TIMEOUT', 'private', 504, True)):
            with self.assertRaises(ServiceError):
                worker._recognize({}, 0, worker.slots)
        self.assertEqual(set(worker.last_error), {'code', 'time'})
        self.assertEqual(worker.last_error['code'], 'UPSTREAM_TIMEOUT')
        stamp = datetime.fromisoformat(worker.last_error['time'])
        self.assertEqual(stamp.utcoffset(), datetime.now().astimezone().utcoffset())


class BusyTests(unittest.TestCase):
    def test_upload_and_retry_have_identical_busy_errors(self):
        from server.api import Application
        application = Application.__new__(Application)
        application.documents = object()
        application.security = MagicMock()
        application.security.authenticate.return_value = {'must_change_password': False}
        with tempfile.TemporaryDirectory() as folder:
            application.config = SimpleNamespace(data_dir=folder)
            with maintenance_lock(folder):
                for method, action in [('PUT', 'image'), ('POST', 'retry')]:
                    with self.subTest(action=action), self.assertRaises(ServiceError) as raised:
                        application.dispatch(method, '/api/documents/1/pages/1/image', {}, b'', '', 'token', '', '') if action == 'image' else application.page_action(method, action, {}, {}, {}, b'', '', {}, '')
                    error = raised.exception
                    self.assertEqual((error.code, error.status, str(error)),
                                     ('BUSY', 429, '系统维护中，请稍后重试'))
                    self.assertTrue(error.retryable)
