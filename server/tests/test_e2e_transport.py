import importlib.util
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from server.config import load_config
from server.ocr_client import ServiceError


class E2ETransportTest(unittest.TestCase):
    def test_real_retry_loop_fails_twice_then_manual_retry_succeeds(self):
        source = Path(__file__).resolve().parents[2] / 'web/tests/e2e-server.py'
        spec = importlib.util.spec_from_file_location('e2e_fixture_server', str(source))
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        config = load_config(environ={})
        data = dict(filename='three-pages.pdf', page=2, pages=3, image='data:image/png;base64,AA==')
        with tempfile.TemporaryDirectory() as folder:
            log = str(Path(folder) / 'events.jsonl')
            with patch.dict(os.environ, OCR_E2E_FAULT_LOG=log), \
                    patch('server.ocr_client.build_opener', return_value=fixture.Transport()):
                with self.assertRaises(ServiceError) as failed:
                    fixture.recognize(dict(data), 1, config, True)
                self.assertEqual(failed.exception.code, 'UPSTREAM_HTTP')
                self.assertEqual(fixture.attempts, 2)
                text, finish, _ = fixture.recognize(dict(data), 1, config, True)
                self.assertIn('2/3', text)
                self.assertEqual(finish, 'stop')
            events = [json.loads(line) for line in Path(log).read_text(encoding='utf-8').splitlines()]
            self.assertEqual([e['attempt'] for e in events if 'attempt' in e], [1, 2, 3])
