"""Run after applying T18-http-limit.patch; checks the HTTP transport body cap."""
import base64
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'server' / 'tests'))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
import test_split as helpers
from test_backend import PNG


class LargeSplitBodyTest(unittest.TestCase):
    setUp = helpers.SplitAPITests.setUp
    request = helpers.SplitAPITests.request
    login = helpers.SplitAPITests.login
    call = helpers.SplitAPITests.call
    create_document = helpers.SplitAPITests.create_document
    get_document = helpers.SplitAPITests.get_document
    prepare = helpers.SplitAPITests.prepare

    def test_large_split_json(self):
        self.prepare()
        image = 'data:image/png;base64,' + base64.b64encode(PNG + b'\0' * 26000).decode('ascii')
        with patch('server.queue_worker.recognize', return_value=('large request accepted', 'stop', None)):
            status, result, _ = self.call('POST', self.path, dict(strips=[image] * 2, version=1))
        self.assertEqual(status, 200, result)


if __name__ == '__main__':
    unittest.main()
