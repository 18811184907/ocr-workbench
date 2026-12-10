"""Security regressions using fictional accounts and local sockets only."""
from dbfixture import database, configure, sqlite_only, MYSQL
from datetime import datetime, timedelta
import http.client
from email.message import Message
import io
import json
import socket
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from server.app import create_server
from server.config import load_config
from server.db import Database
from server.ocr_client import ServiceError
from server.security import Security, verify_password, hash_password
from test_backend import running


class PasswordFixTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.db = database(self, self.temp.name)
        self.addCleanup(self.db.close)
        self.security = Security(self.db, load_config(environ={}))
        self.user, _ = self.security.create_user('fiction', 'Fiction', 'operator', 'Fiction123', False)

    def test_password_work_does_not_hold_write_lock(self):
        def unlocked(function):
            def check(*args):
                self.assertEqual(self.db._depth, 0)
                return function(*args)
            return check
        with patch('server.security.verify_password', side_effect=unlocked(verify_password)), \
                patch('server.security.hash_password', side_effect=unlocked(hash_password)):
            token, user = self.security.login('fiction', 'Fiction123')
            self.security.change_password(user, token, 'Fiction123', 'Changed123')
            self.security.reset_password(user['id'])

    def test_locked_login_still_hashes(self):
        until = (datetime.now().astimezone() + timedelta(minutes=10)).isoformat()
        self.db.execute('UPDATE users SET locked_until=?', (until,))
        with patch('server.security.verify_password', wraps=verify_password) as verify:
            with self.assertRaises(ServiceError) as error:
                self.security.login('fiction', 'Fiction123')
            self.assertEqual(error.exception.code, 'LOCKED')
            self.assertEqual(verify.call_count, 1)

    def test_database_writes_continue_during_password_verification(self):
        token, user = self.security.login('fiction', 'Fiction123')
        for operation in (lambda: self.security.login('fiction', 'Fiction123'),
                          lambda: self.security.change_password(user, token, 'Fiction123', 'Changed123')):
            entered, release, written = threading.Event(), threading.Event(), threading.Event()
            errors = []
            def slow_verify(*args):
                entered.set()
                if not release.wait(2):
                    raise AssertionError('hash barrier timed out')
                return verify_password(*args)
            def authenticate():
                try:
                    operation()
                except Exception as exc:
                    errors.append(exc)
            def write():
                with self.db.transaction():
                    self.db.execute("UPDATE settings SET value='30' WHERE `key`='session_idle_minutes'")
                written.set()
            with patch('server.security.verify_password', side_effect=slow_verify):
                reader = threading.Thread(target=authenticate)
                reader.start()
                self.assertTrue(entered.wait(1))
                writer = threading.Thread(target=write)
                writer.start()
                try:
                    self.assertTrue(written.wait(.5), 'PBKDF2 prevented unrelated database writes')
                finally:
                    release.set()
                    reader.join(3)
                    writer.join(3)
            self.assertFalse(reader.is_alive())
            self.assertFalse(writer.is_alive())
            self.assertEqual(errors, [])

    def test_failed_ip_limit_and_expiry(self):
        with patch('server.security.verify_password', return_value=False):
            for _ in range(20):
                with self.assertRaises(ServiceError) as error:
                    self.security.login('missing', 'Bad12345', '192.0.2.4')
                self.assertEqual(error.exception.code, 'BAD_CREDENTIALS')
            with self.assertRaises(ServiceError) as error:
                self.security.login('missing', 'Bad12345', '192.0.2.4')
            self.assertEqual(error.exception.code, 'TOO_MANY_ATTEMPTS')
            with self.assertRaises(ServiceError) as other:
                self.security.login('missing', 'Bad12345', '192.0.2.5')
            self.assertEqual(other.exception.code, 'BAD_CREDENTIALS')
            with patch('server.security.time.monotonic', return_value=time.monotonic() + 61):
                with self.assertRaises(ServiceError) as expired:
                    self.security.login('missing', 'Bad12345', '192.0.2.4')
                self.assertEqual(expired.exception.code, 'BAD_CREDENTIALS')

    def test_password_same_rejected_and_old_failures_lock(self):
        token, user = self.security.login('fiction', 'Fiction123')
        with self.assertRaises(ServiceError) as same:
            self.security.change_password(user, token, 'Fiction123', 'Fiction123')
        self.assertEqual(same.exception.status, 400)
        for index in range(5):
            with self.assertRaises(ServiceError) as wrong:
                self.security.change_password(user, token, 'Wrong123', 'Changed123')
            self.assertEqual(wrong.exception.code, 'LOCKED' if index == 4 else 'BAD_CREDENTIALS')
        self.assertEqual(self.db.one('SELECT failed_count FROM users')['failed_count'], 5)
        with self.assertRaises(ServiceError) as locked:
            self.security.change_password(user, token, 'Fiction123', 'Changed123')
        self.assertEqual(locked.exception.code, 'LOCKED')

    def test_concurrent_password_replacement_cannot_use_stale_hash(self):
        replacement = hash_password('Replacement123')
        def replace(password, encoded):
            self.db.execute('UPDATE users SET password_hash=?', (replacement,))
            return verify_password(password, encoded)
        with patch('server.security.verify_password', side_effect=replace):
            with self.assertRaises(ServiceError):
                self.security.login('fiction', 'Fiction123')
        self.assertEqual(self.db.one('SELECT COUNT(*) n FROM sessions')['n'], 0)


class TransportFixTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = load_config(environ={})
        self.config.data_dir, self.config.mock = self.temp.name, True
        self.config.max_connections = 2
        self.config.body_timeout_seconds = 0.3
        self.server = create_server(configure(self, self.config), port=0)
        self.context = running(self.server)
        self.context.__enter__()
        self.addCleanup(self.context.__exit__, None, None, None)
        self.server.security.create_user('fiction', 'Fiction', 'operator', 'Fiction123', False)
        token, _ = self.server.security.login('fiction', 'Fiction123')
        self.cookie = 'ocr_sid=' + token

    def raw_headers(self, path, length, cookie=''):
        sock = socket.create_connection(('127.0.0.1', self.server.server_port), 2)
        sock.settimeout(2)
        sock.sendall(('POST {} HTTP/1.1\r\nHost: localhost\r\nX-OCR-Request: 1\r\n'
                      'Content-Type: application/json\r\nContent-Length: {}\r\nCookie: {}\r\n\r\n'
                      .format(path, length, cookie)).encode('ascii'))
        return sock

    def test_unauthenticated_rejected_before_body(self):
        for length, status in [(10, b'401'), (4097, b'413')]:
            with self.raw_headers('/api/documents', length) as sock:
                self.assertIn(status, sock.recv(4096).split(b'\r\n')[0])
        with self.raw_headers('/api/auth/login', 4097) as sock:
            self.assertIn(b'413', sock.recv(4096).split(b'\r\n')[0])

    def test_repeated_csrf_early_rejection_with_sent_body(self):
        body = json.dumps({'username': 'fiction', 'password': 'Fiction123'}).encode('ascii')
        for _ in range(20):
            conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=2)
            try:
                conn.request('POST', '/api/auth/login', body,
                             {'Content-Type': 'application/json'})
                response = conn.getresponse()
                self.assertEqual(response.status, 403)
                self.assertEqual(json.loads(response.read())['error']['code'], 'CSRF')
            finally:
                conn.close()

    def test_response_close_drains_only_unread_request_body(self):
        class FragmentedSocket:
            def __init__(self):
                self.pending = [b'first body fragment', b'last body fragment', b'']
            def settimeout(self, timeout):
                pass
            def shutdown(self, direction):
                pass
            def recv(self, size):
                return self.pending.pop(0)
        for complete in (False, True):
            with self.subTest(body_complete=complete):
                handler = object.__new__(self.server.RequestHandlerClass)
                handler.command, handler.path = 'POST', '/api/documents'
                handler.request_version, handler.requestline = 'HTTP/1.1', 'POST /api/documents HTTP/1.1'
                handler.headers = Message()
                handler.headers['Content-Length'] = '100'
                handler.wfile, handler.connection = io.BytesIO(), FragmentedSocket()
                handler.body_complete = complete
                self.assertTrue(handler.send_body(400, b'{}'))
                self.assertIn(b'400', handler.wfile.getvalue().split(b'\r\n')[0])
                self.assertEqual(bool(handler.connection.pending), complete)

    def test_document_body_limit_before_read(self):
        with self.raw_headers('/api/documents', 256 * 1024 + 1, self.cookie) as sock:
            self.assertIn(b'400', sock.recv(4096).split(b'\r\n')[0])

    def test_body_has_overall_deadline_despite_trickle(self):
        with self.raw_headers('/api/documents', 20, self.cookie) as sock:
            started = time.monotonic()
            for _ in range(3):
                try:
                    sock.sendall(b' ')
                except OSError:
                    break
                time.sleep(.09)
            response = sock.recv(4096)
            self.assertIn(b'408', response.split(b'\r\n')[0])
            self.assertLess(time.monotonic() - started, 1)

    def test_thread_capacity_returns_503_and_recovers(self):
        self.config.body_timeout_seconds = 5
        first = self.raw_headers('/api/auth/login', 20)
        second = self.raw_headers('/api/auth/login', 20)
        try:
            time.sleep(.05)
            for _ in range(20):
                with self.raw_headers('/api/auth/login', 20) as excess:
                    response = b''
                    try:
                        while b'\r\n\r\n' not in response:
                            chunk = excess.recv(4096)
                            if not chunk:
                                break
                            response += chunk
                    except (ConnectionResetError, ConnectionAbortedError):
                        pass
                    if response:
                        self.assertIn(b'503', response.split(b'\r\n')[0])
                        self.assertIn(b'Connection: close', response)
        finally:
            first.close()
            second.close()
        time.sleep(.35)
        conn = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=2)
        try:
            conn.request('GET', '/api/health')
            self.assertEqual(conn.getresponse().status, 200)
        finally:
            conn.close()

    def test_capacity_rejection_closes_without_reading_fragmented_socket(self):
        class FragmentedSocket:
            def __init__(self):
                self.pending = [b'POST /api/auth/login HTTP/1.1\r\n',
                                b'Host: localhost\r\nContent-Length: 20\r\n\r\n', b'']
                self.response = b''
            def settimeout(self, timeout):
                pass
            def setblocking(self, blocking):
                self.blocking = blocking
            def sendall(self, data):
                self.response += data
            def shutdown(self, direction):
                pass
            def recv(self, size):
                return self.pending.pop(0)
        request = FragmentedSocket()
        slots = self.server.connection_slots
        slots.acquire()
        slots.acquire()
        try:
            with patch.object(self.server, 'shutdown_request'):
                self.server.process_request(request, ('127.0.0.1', 1))
            self.assertIn(b'503', request.response.split(b'\r\n')[0])
            self.assertFalse(request.blocking)
            self.assertEqual(len(request.pending), 3, 'capacity rejection must not drain peer data')
        finally:
            slots.release()
            slots.release()

    def test_capacity_drain_deadline_keeps_accept_loop_responsive(self):
        slots = self.server.connection_slots
        slots.acquire()
        slots.acquire()
        try:
            with self.raw_headers('/api/auth/login', 20) as first:
                try:
                    response = first.recv(4096)
                except (ConnectionResetError, ConnectionAbortedError):
                    response = b''
                if response:
                    self.assertIn(b'503', response.split(b'\r\n')[0])
                # Keep the first peer open without EOF or more bytes. The next
                # rejected connection must still receive its response promptly.
                started = time.monotonic()
                with self.raw_headers('/api/auth/login', 20) as second:
                    try:
                        response = second.recv(4096)
                    except (ConnectionResetError, ConnectionAbortedError):
                        response = b''
                    if response:
                        self.assertIn(b'503', response.split(b'\r\n')[0])
                    self.assertLess(time.monotonic() - started, .5)
        finally:
            slots.release()
            slots.release()
