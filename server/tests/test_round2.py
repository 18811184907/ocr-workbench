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

    def test_predecode_limit(self):
        with patch('server.ocr_client.base64.b64decode', side_effect=AssertionError('decoded')):
            with self.assertRaises(ServiceError) as caught:
                validate_page(page(), self.config(MAX_IMAGE_BYTES=4))
        self.assertEqual(caught.exception.code, 'TOO_LARGE')

    def test_missing_explicit_config(self):
        with self.assertRaisesRegex(ValueError, '配置文件不存在'):
            load_config('server/tests/does-not-exist.json', {})
        self.assertEqual(load_config(environ={}).max_concurrency, 2)

    def test_strict_length_and_close(self):
        with running(create_server(self.config(), port=0)) as server:
            for length in ['1_0', '+5', '5 ', ' 5']:
                conn = socket.create_connection(('127.0.0.1', server.server_port), 3)
                conn.sendall(('POST /api/ocr/page HTTP/1.1\r\nHost: local\r\nContent-Type: application/json\r\nContent-Length: '+length+'\r\n\r\nxxxxx').encode())
                response = http.client.HTTPResponse(conn)
                response.begin()
                self.assertEqual(response.status, 400)
                self.assertEqual(response.getheader('Connection'), 'close')
                response.read()
                conn.close()

    def test_inflight_before_body(self):
        with running(create_server(self.config(MAX_CONCURRENCY=1, TIMEOUT=2), port=0)) as server:
            connections = []
            try:
                for _ in range(2):
                    conn = socket.create_connection(('127.0.0.1', server.server_port), 3)
                    conn.sendall(b'POST /api/ocr/page HTTP/1.1\r\nHost: local\r\nContent-Type: application/json\r\nContent-Length: 100\r\n\r\n')
                    connections.append(conn)
                import time
                time.sleep(.1)
                conn = socket.create_connection(('127.0.0.1', server.server_port), 3)
                connections.append(conn)
                conn.sendall(b'POST /api/ocr/page HTTP/1.1\r\nHost: local\r\nContent-Type: application/json\r\nContent-Length: 100\r\n\r\n')
                response = http.client.HTTPResponse(conn)
                response.begin()
                self.assertEqual(response.status, 429)
                self.assertEqual(json.loads(response.read())['error']['code'], 'BUSY')
            finally:
                for conn in connections:
                    conn.close()

    def test_truncated_upstream(self):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        class Short(BaseHTTPRequestHandler):
            def log_message(self, *args): pass
            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(200)
                self.send_header('Content-Length', '100')
                self.end_headers()
                self.wfile.write(b'0123456789')
                self.close_connection = True
        with running(ThreadingHTTPServer(('127.0.0.1', 0), Short)) as upstream:
            config = self.config(API_URL='http://127.0.0.1:'+str(upstream.server_port))
            with running(create_server(config, port=0)) as server:
                status, _, body = self.request(server, data=page())
                self.assertEqual(status, 502)
                self.assertEqual(json.loads(body)['error']['code'], 'UPSTREAM_BAD_RESPONSE')

    def test_unexpected_exception(self):
        with running(create_server(self.config(), port=0)) as server:
            with patch('server.app.recognize', side_effect=KeyError('private')):
                status, _, body = self.request(server, data=page())
            self.assertEqual(status, 500)
            self.assertNotIn(b'private', body)

    def test_disconnect_at_headers(self):
        server = create_server(self.config(), port=0)
        handler = object.__new__(server.RequestHandlerClass)
        handler.wfile = io.BytesIO()
        handler.send_response = lambda status: (_ for _ in ()).throw(ConnectionResetError())
        try:
            self.assertFalse(handler.send_body(200, b'ok'))
            self.assertTrue(handler.client_gone)
        finally:
            server.server_close()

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

    def test_discard_limits(self):
        server = create_server(self.config(), port=0)
        handler = object.__new__(server.RequestHandlerClass)
        from unittest.mock import Mock
        handler.connection = Mock()
        handler.rfile = Mock()
        handler.rfile.read1.side_effect = lambda size: b'x' * size
        try:
            before = __import__('time').monotonic()
            handler.discard_body()
            self.assertLess(__import__('time').monotonic() - before, .5)
            self.assertEqual(sum(call.args[0] for call in handler.rfile.read1.call_args_list), 1048576)
            self.assertTrue(handler.close_connection)
        finally:
            server.server_close()

    def test_client_gone_result_and_no_second_response(self):
        server = create_server(self.config(), port=0)
        calls = []
        def disconnected(handler, status, *args):
            calls.append(status)
            raise BrokenPipeError()
        try:
            with running(server), patch.object(server.RequestHandlerClass, 'send_response', disconnected):
                with self.assertLogs('ocr.server', level='INFO') as logs:
                    with self.assertRaises(http.client.RemoteDisconnected):
                        self.request(server, data={})
                self.assertIn('code=CLIENT_GONE', str(logs.output))
                self.assertNotIn('code=INTERNAL', str(logs.output))
                self.assertEqual(calls, [400])
        finally:
            server.server_close()

    def test_script_format_and_mime(self):
        from pathlib import Path
        import tempfile
        for name in ['start.cmd', 'start-mock.cmd']:
            raw = Path(name).read_bytes()
            self.assertNotIn(b'\n', raw.replace(b'\r\n', b''))
            self.assertIn(b'where python', raw)
            self.assertIn('未找到 Python，请使用便携包或安装 Python 3.8 以上版本'.encode(), raw)
        self.assertIn('*.cmd text eol=crlf', Path('.gitattributes').read_text())
        with tempfile.TemporaryDirectory() as folder:
            for extension in ['webp', 'ico', 'map']:
                Path(folder, 'test.' + extension).write_bytes(b'fixture')
            with running(create_server(self.config(), port=0, web_root=folder)) as server:
                self.assertEqual(server.RequestHandlerClass.timeout, 30)
                for extension, mime in [('webp','image/webp'), ('ico','image/x-icon'), ('map','application/json')]:
                    status, headers, _ = self.request(server, '/test.' + extension)
                    self.assertEqual(status, 200)
                    self.assertEqual(headers['Content-Type'], mime)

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
        result = subprocess.run([sys.executable, 'server/app.py', '--config', 'server/tests/missing.json'],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertIn('配置文件不存在', result.stderr.decode(errors='replace'))
