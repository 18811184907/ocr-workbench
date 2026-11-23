import io
import json
import http.client
import socket
import threading
import unittest
from unittest.mock import patch
import test_backend
from test_backend import running, page, PNG
from server.app import create_server
from server.config import load_config
from server.ocr_client import validate_page, recognize, ServiceError

class Round2(unittest.TestCase):
    config = test_backend.BackendTest.config
    request = test_backend.BackendTest.request

    def test_v2_config_aliases_boolean_ranges_and_environment(self):
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            config_path = Path(folder) / 'config.json'
            config_path.write_text(json.dumps(dict(timeout=12, retries=2, host='127.0.0.2', port=8000,
                                                  data_dir=folder, cookie_secure=True, trusted_proxy=False,
                                                  mock=False, max_pages=23, max_file_bytes=12345)), encoding='utf-8')
            config = load_config(str(config_path), {'OCR_COOKIE_SECURE': 'false', 'OCR_TRUSTED_PROXY': '1',
                                                  'OCR_MOCK': 'true', 'OCR_PORT': '9000', 'OCR_RETRIES': '3',
                                                  'OCR_TIMEOUT': '14'})
            self.assertEqual((config.timeout_seconds, config.upstream_retries), (14, 3))
            self.assertEqual((config.cookie_secure, config.trusted_proxy, config.mock), (False, True, True))
            self.assertEqual((config.host, config.port, config.data_dir), ('127.0.0.2', 9000, folder))
            self.assertEqual((config.max_pages, config.max_file_bytes), (23, 12345))
            config = load_config(str(config_path), {})
            self.assertEqual((config.timeout_seconds, config.upstream_retries), (12, 2))
        for key, value in [('OCR_PORT', '65536'), ('OCR_PORT', '0'), ('OCR_PORT', 'true'),
                           ('OCR_COOKIE_SECURE', 'maybe'), ('OCR_TRUSTED_PROXY', '2'),
                           ('OCR_MOCK', 'yes'), ('OCR_HOST', ''), ('OCR_DATA_DIR', ''),
                           ('OCR_MAX_PAGES', '0'), ('OCR_MAX_FILE_BYTES', '-1')]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                load_config(environ={key: value})

    def test_platform_default_paths(self):
        import subprocess
        import sys
        import os
        script = ('import sys,json;sys.path.insert(0,sys.argv[2]);sys.platform=sys.argv[1];'
                  'from server.config import DEFAULT_PATH,DEFAULTS;'
                  'print(json.dumps([str(DEFAULT_PATH),DEFAULTS["data_dir"]]))')
        for platform in ('linux', 'win32'):
            from pathlib import Path
            result = subprocess.run([sys.executable, '-c', script, platform, str(Path(__file__).resolve().parents[2])], stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE, env=dict(os.environ, PYTHONIOENCODING='utf-8'), timeout=5)
            self.assertEqual(result.returncode, 0, result.stderr)
            config_path, data_dir = json.loads(result.stdout)
            if platform == 'linux':
                self.assertEqual(config_path.replace('\\', '/'), '/etc/ocr-workbench/config.json')
                self.assertEqual(data_dir.replace('\\', '/'), '/var/lib/ocr-workbench')
            else:
                from pathlib import Path
                root = Path(__file__).resolve().parents[2]
                self.assertEqual(Path(config_path), root / 'config.json')
                self.assertEqual(Path(data_dir), root / 'data')

    def test_truncated_upstream(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        class Short(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200)
                self.send_header('Content-Length', '100')
                self.end_headers()
                self.wfile.write(b'0123456789')
                self.close_connection = True

        with running(ThreadingHTTPServer(('127.0.0.1', 0), Short)) as upstream:
            config = self.config(API_URL='http://127.0.0.1:' + str(upstream.server_port))
            with self.assertRaises(ServiceError) as caught:
                recognize(page(), len(PNG), config)
            self.assertEqual(caught.exception.code, 'UPSTREAM_BAD_RESPONSE')

    def test_predecode_limit(self):
        with patch('server.ocr_client.base64.b64decode', side_effect=AssertionError('decoded')):
            with self.assertRaises(ServiceError) as caught:
                validate_page(page(), self.config(MAX_IMAGE_BYTES=4))
        self.assertEqual(caught.exception.code, 'TOO_LARGE')

    def test_missing_explicit_config(self):
        with self.assertRaisesRegex(ValueError, '配置文件不存在'):
            load_config('server/tests/does-not-exist.json', {})
        self.assertEqual(load_config(environ={}).max_concurrency, 4)






    def test_reset_not_retried(self):
        with patch('server.ocr_client.build_opener') as build, patch('server.ocr_client.time.sleep') as sleep:
            build.return_value.open.side_effect = ConnectionResetError()
            with self.assertRaises(ServiceError) as caught:
                recognize(page(), len(PNG), self.config(API_URL='http://localhost'))
            self.assertEqual(caught.exception.code, 'UPSTREAM_UNREACHABLE')
            self.assertEqual(build.return_value.open.call_count, 1)
            sleep.assert_not_called()

    def test_connection_retry_delay_and_read_failure(self):
        from urllib.error import URLError
        for error in [ConnectionRefusedError(), socket.gaierror(), URLError(ConnectionRefusedError())]:
            with patch('server.ocr_client.build_opener') as build, patch('server.ocr_client.time.sleep') as sleep:
                build.return_value.open.side_effect = error
                with self.assertRaises(ServiceError):
                    recognize(page(), len(PNG), self.config(API_URL='http://localhost'))
                self.assertEqual(build.return_value.open.call_count, 2)
                sleep.assert_called_once_with(1)
        with patch('server.ocr_client.build_opener') as build, patch('server.ocr_client.time.sleep') as sleep:
            build.return_value.open.return_value.__enter__.return_value.read.side_effect = ConnectionRefusedError()
            with self.assertRaises(ServiceError):
                recognize(page(), len(PNG), self.config(API_URL='http://localhost'))
            self.assertEqual(build.return_value.open.call_count, 1)
            sleep.assert_not_called()




    def test_exact_image_limit_and_cleanup(self):
        self.assertEqual(validate_page(page(), self.config(MAX_IMAGE_BYTES=len(PNG))), len(PNG))
        data = page()
        with patch('server.ocr_client.build_opener') as build:
            build.return_value.open.side_effect = ConnectionResetError()
            with self.assertRaises(ServiceError):
                recognize(data, len(PNG), self.config(API_URL='http://localhost'))
        self.assertNotIn('image', data)

    def test_explicit_missing_config_cli(self):
        import subprocess
        import sys
        import os
        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        result = subprocess.run([sys.executable, 'server/app.py', '--config', 'server/tests/missing.json'],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5, env=env)
        self.assertEqual(result.returncode, 2)
        self.assertIn('配置文件不存在', result.stderr.decode(errors='replace'))
