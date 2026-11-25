import unittest
from types import SimpleNamespace
from unittest.mock import patch

from server.ocr_client import recognize, ServiceError


class MockTableTest(unittest.TestCase):
    @patch('server.ocr_client.time.sleep')
    def test_table_and_existing_mock_rules(self, sleep):
        def run(name):
            return recognize(dict(filename=name, page=1, pages=1), 42,
                             SimpleNamespace(), mock=True)
        text, finish, usage = run('demo-table.png')
        rows = [line for line in text.splitlines() if line.startswith('|')]
        self.assertEqual(len(rows), 4)
        self.assertIn('说明', text)
        self.assertEqual((finish, usage), ('stop', None))
        self.assertEqual(run('blank-table.png')[0], '')
        self.assertEqual(run('long-table.png')[1], 'length')
        self.assertIn('图片字节数：42', run('ordinary.png')[0])
        with self.assertRaises(ServiceError):
            run('fail-table.png')
