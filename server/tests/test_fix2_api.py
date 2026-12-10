"""Upload transaction boundaries and bounded history queries."""
from dbfixture import database, configure, sqlite_only, MYSQL
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from server.api import Application
from server.admin_api import pagination
from server.config import load_config
from server.ocr_client import ServiceError


class APIRegressionTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        config = load_config(environ={})
        config.data_dir, config.mock = self.temp.name, True
        with patch('server.api.QueueWorker.start'), patch('server.api.Retention.start'):
            self.app = Application(configure(self, config))
        self.addCleanup(self.app.close)
        self.user, _ = self.app.security.create_user('sample', 'Sample', 'operator', 'Example1234', must_change=False)
        self.doc = self.app.documents.create({'name': 'sample', 'page_count': 1}, self.user, '', config)

    def upload(self):
        return self.app.dispatch('PUT', '/api/documents/{}/pages/1/image'.format(self.doc['id']),
                                 {}, b'\x89PNG\r\n\x1a\nexample', 'image/png', 'token', '', '')

    def test_fsync_outside_write_transaction(self):
        depths = []
        with patch.object(self.app.security, 'authenticate', return_value=self.user), \
                patch('server.storage.os.fsync', side_effect=lambda fd: depths.append(self.app.db._depth)):
            self.upload()
        self.assertEqual(depths, [0])

    def test_disk_reserve_includes_upload_size(self):
        reserve = self.app.config.min_free_disk_mb * 1024 * 1024
        with patch.object(self.app.security, 'authenticate', return_value=self.user), \
                patch('server.api.shutil.disk_usage', return_value=SimpleNamespace(free=reserve + 1)):
            with self.assertRaises(ServiceError) as error:
                self.upload()
        self.assertEqual(error.exception.code, 'DISK_FULL')

    def test_failed_database_update_cleans_staged_image(self):
        with patch.object(self.app.security, 'authenticate', return_value=self.user), \
                patch.object(self.app.documents, 'reset_review', side_effect=RuntimeError('controlled')):
            with self.assertRaises(RuntimeError):
                self.upload()
        self.assertEqual(list(self.app.storage.images.rglob('*.*')), [])
        self.assertIsNone(self.app.db.one('SELECT image_path FROM pages')['image_path'])

    def test_pagination_limit(self):
        self.assertEqual(pagination({'page': '100000'}), (100000, 20))
        for value in ('100001', '-1', 'invalid'):
            with self.assertRaises(ServiceError):
                pagination({'page': value})

    def test_rename_failure_rolls_back_database_and_cleans_temp(self):
        with patch.object(self.app.security, 'authenticate', return_value=self.user), \
                patch.object(self.app.storage, 'commit', side_effect=OSError('controlled')):
            with self.assertRaises(OSError):
                self.upload()
        self.assertIsNone(self.app.db.one('SELECT image_path FROM pages')['image_path'])
        self.assertFalse(any(p.is_file() for p in self.app.storage.images.rglob('*')))

    def test_invalid_image_is_rejected_without_staging(self):
        with self.assertRaises(ServiceError):
            self.app.storage.stage(b'invalid', 'image/png')
        self.assertFalse(any(p.is_file() for p in self.app.storage.images.rglob('*')))

    def test_history_aggregation_is_filtered_before_grouping(self):
        statements = []
        execute = self.app.db.execute
        def trace(sql, args=()):
            statements.append(sql)
            return execute(sql, args)
        with patch.object(self.app.db, 'execute', side_effect=trace):
            result = self.app.history({'q': 'sample', 'recognition': 'waiting'}, self.user)
        self.assertEqual(result['total'], 1)
        aggregate = next(sql for sql in statements if 'GROUP BY' in sql)
        self.assertIn('filtered', aggregate)
        self.assertIn('document_id IN (SELECT id FROM filtered)', aggregate)
