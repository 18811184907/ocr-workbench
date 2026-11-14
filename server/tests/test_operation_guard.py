import tempfile
import threading
import time
import unittest

from server import maintenance
from server.maintenance import maintenance_lock, operation_guard


class OperationGuardTest(unittest.TestCase):
    # 回归：上传/重试之间曾因争抢独占维护锁而互相报「系统维护中」。
    def test_concurrent_operations_do_not_block_each_other(self):
        with tempfile.TemporaryDirectory() as folder:
            with operation_guard(folder) as first, operation_guard(folder) as second:
                self.assertTrue(first)
                self.assertTrue(second)

    def test_operation_rejected_while_maintenance_active(self):
        with tempfile.TemporaryDirectory() as folder:
            with maintenance_lock(folder) as acquired:
                self.assertTrue(acquired)
                with operation_guard(folder) as allowed:
                    self.assertFalse(allowed)
            with operation_guard(folder) as allowed:
                self.assertTrue(allowed)

    def test_maintenance_waits_for_running_operation(self):
        with tempfile.TemporaryDirectory() as folder:
            entered, release, order = threading.Event(), threading.Event(), []

            def operation():
                with operation_guard(folder) as allowed:
                    self.assertTrue(allowed)
                    entered.set()
                    release.wait(2)
                    order.append('operation_done')

            worker = threading.Thread(target=operation)
            worker.start()
            self.assertTrue(entered.wait(2))
            threading.Timer(0.3, release.set).start()
            with maintenance_lock(folder) as acquired:
                self.assertTrue(acquired)
                order.append('maintenance')
            worker.join(2)
            self.assertEqual(order, ['operation_done', 'maintenance'])

    def test_maintenance_gives_up_when_operation_does_not_finish(self):
        with tempfile.TemporaryDirectory() as folder:
            original = maintenance.DRAIN_SECONDS
            maintenance.DRAIN_SECONDS = 0.2
            try:
                with operation_guard(folder) as allowed:
                    self.assertTrue(allowed)
                    started = time.monotonic()
                    with maintenance_lock(folder) as acquired:
                        self.assertFalse(acquired)
                    self.assertLess(time.monotonic() - started, 2)
                # 放弃后不得残留目录锁
                with operation_guard(folder) as allowed:
                    self.assertTrue(allowed)
            finally:
                maintenance.DRAIN_SECONDS = original
