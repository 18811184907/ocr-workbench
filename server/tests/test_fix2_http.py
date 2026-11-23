"""HTTP and login admission regressions; all peers and accounts are fictional."""
from dbfixture import database, configure, sqlite_only, MYSQL
import errno
import http.client
import io
import json
import socket
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch

from server import app
from server.config import load_config
from server.db import Database
from server.ocr_client import ServiceError
from server.security import Security
from test_backend import running


class LoginAdmissionTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = database(self, self.temp.name)
        self.addCleanup(self.db.close)
        self.security = Security(self.db, load_config(environ={}))

    def test_64_concurrent_failures_admit_only_20_hashes_and_audits(self):
        start = threading.Barrier(64)
        def login(index):
            start.wait()
            try:
                self.security.login('missing', 'Invalid123', '192.0.2.1')
            except ServiceError as exc:
                return exc.code
        def verify(*args):
            time.sleep(.05)
            return False
        with patch('server.security.verify_password', side_effect=verify) as hashed:
            with ThreadPoolExecutor(max_workers=64) as pool:
                codes = list(pool.map(login, range(64)))
        self.assertEqual(hashed.call_count, 20)
        self.assertEqual(codes.count('BAD_CREDENTIALS'), 20)
        self.assertEqual(codes.count('TOO_MANY_ATTEMPTS'), 44)
        self.assertEqual(self.db.one("SELECT COUNT(*) n FROM audit_log WHERE action='login_failed'")['n'], 20)

    def test_ipv6_64_and_success_does_not_consume_failure_budget(self):
        self.security.create_user('fiction', 'Fiction', 'operator', 'Fiction123', False)
        with patch('server.security.verify_password', return_value=True):
            for _ in range(25):
                self.security.login('fiction', 'Fiction123', '2001:db8:1:2::1')
        with patch('server.security.verify_password', return_value=False):
            for index in range(20):
                with self.assertRaises(ServiceError) as failure:
                    self.security.login('missing', 'Invalid123', '2001:db8:1:2::{:x}'.format(index + 1))
                self.assertEqual(failure.exception.code, 'BAD_CREDENTIALS')
            with self.assertRaises(ServiceError) as limited:
                self.security.login('missing', 'Invalid123', '2001:db8:1:2::ffff')
            self.assertEqual(limited.exception.code, 'TOO_MANY_ATTEMPTS')
            with self.assertRaises(ServiceError) as other:
                self.security.login('missing', 'Invalid123', '2001:db8:1:3::1')
            self.assertEqual(other.exception.code, 'BAD_CREDENTIALS')

    def test_expired_other_buckets_are_swept_only_every_60_seconds(self):
        with patch('server.security.time.monotonic', return_value=100):
            self.security._reserve_login('192.0.2.1')
        with patch('server.security.time.monotonic', return_value=159):
            self.security._reserve_login('192.0.2.2')
        self.assertIn('192.0.2.1', self.security._failed_ips)
        with patch('server.security.time.monotonic', return_value=160):
            self.security._reserve_login('192.0.2.2')
        self.assertNotIn('192.0.2.1', self.security._failed_ips)


class HTTPBoundsTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = load_config(environ={})
        self.config.data_dir, self.config.mock = self.temp.name, True
        self.config.header_timeout_seconds = 1
        self.server = app.create_server(configure(self, self.config), port=0)
        self.context = running(self.server)
        self.context.__enter__()
        self.addCleanup(self.context.__exit__, None, None, None)
        self.server.security.create_user('fiction', 'Fiction', 'operator', 'Fiction123', False)
        token, _ = self.server.security.login('fiction', 'Fiction123')
        self.cookie = 'ocr_sid=' + token

    def request(self, path, raw):
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=3)
        try:
            conn.request('POST', path, raw, {'Content-Type': 'application/json',
                         'Cookie': self.cookie, 'X-OCR-Request': '1'})
            response = conn.getresponse()
            return response.status, response.read()
        finally:
            conn.close()

    def test_json_depth_limit_and_parser_recursion(self):
        for count in (65, 1200):
            raw = ('{"name":"fiction","page_count":1,"nested":' + '[' * count + '0' + ']' * count + '}').encode()
            self.assertEqual(self.request('/api/documents', raw)[0], 400)
        raw = ('{"name":"fiction","page_count":1,"nested":' + '[' * 63 + '0' + ']' * 63 + '}').encode()
        self.assertEqual(self.request('/api/documents', raw)[0], 200)

    def test_general_json_limit_and_region_exception(self):
        raw = json.dumps({'unused': 'x' * 65536}).encode()
        self.assertEqual(self.request('/api/auth/password', raw)[0], 413)
        # Region requests may carry a base64 image above the default JSON cap.
        status, body = self.request('/api/documents/999/pages/1/region', raw)
        self.assertNotEqual(status, 413)

    def test_slow_request_line_and_headers_have_one_deadline(self):
        for prefix in (b'G', b'GET /api/health HTTP/1.1\r\nX-Slow: '):
            with socket.create_connection(('127.0.0.1', self.server.server_port), 3) as sock:
                sock.settimeout(2)
                sock.sendall(prefix)
                started = time.monotonic()
                while time.monotonic() - started < 1.2:
                    try:
                        sock.sendall(b'x')
                    except OSError:
                        break
                    time.sleep(.15)
                try:
                    self.assertEqual(sock.recv(1024), b'')
                except (ConnectionResetError, ConnectionAbortedError):
                    pass
                self.assertLess(time.monotonic() - started, 2)

    def test_defaults(self):
        config = load_config(environ={})
        self.assertEqual(config.max_connections, 128)
        self.assertEqual(config.header_timeout_seconds, 15)
        self.assertEqual(config.service_user, 'ocr')

    def test_windows_listener_uses_exclusive_address(self):
        fake_socket = unittest.mock.Mock()
        fake_socket.getsockname.return_value = ('127.0.0.1', 12345)
        with patch.object(self.server, 'socket', fake_socket), patch('server.app.sys.platform', 'win32'), \
                patch.object(socket, 'SO_EXCLUSIVEADDRUSE', 12345, create=True):
            self.server.server_bind()
        fake_socket.setsockopt.assert_any_call(socket.SOL_SOCKET, 12345, 1)

    def test_capacity_does_not_read_or_block(self):
        request = unittest.mock.Mock()
        slots = self.server.connection_slots
        for _ in range(self.config.max_connections):
            slots.acquire()
        try:
            with patch.object(self.server, 'shutdown_request'):
                self.server.process_request(request, ('127.0.0.1', 1))
            request.setblocking.assert_called_once_with(False)
            request.recv.assert_not_called()
            request.sendall.assert_called_once()
        finally:
            for _ in range(self.config.max_connections):
                slots.release()


class StartupErrorTest(unittest.TestCase):
    def test_only_binding_errors_receive_port_hint(self):
        for code, hint in ((errno.EADDRINUSE, True), (errno.EACCES, True), (errno.EIO, False)):
            output = io.StringIO()
            with patch('sys.argv', ['app']), patch('server.app.create_server', side_effect=OSError(code, 'fictional')), \
                    patch('sys.stderr', output):
                self.assertEqual(app.main(), 2)
            self.assertEqual('port' in output.getvalue(), hint)
