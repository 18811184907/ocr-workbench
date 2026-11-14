import base64
import contextlib
import http.client
import json
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch
from server.app import create_server
from server.config import load_config
from server.ocr_client import ServiceError, recognize, validate_page

PNG = b'\x89PNGtest'


def page(name='sample.png', raw=PNG, mime='png'):
    return dict(image='data:image/{};base64,'.format(mime) + base64.b64encode(raw).decode(),
                filename=name, page=1, pages=1, request_id='test-id')


@contextlib.contextmanager
def running(server):
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


class BackendTest(unittest.TestCase):
    def config(self, **values):
        env = {'OCR_' + key: str(value) for key, value in values.items()}
        return load_config(environ=env)

    def request(self, server, path='/api/ocr/page', data=None):
        conn = http.client.HTTPConnection('127.0.0.1', server.server_port, timeout=4)
        conn.request('POST' if data is not None else 'GET', path,
                     json.dumps(data) if data is not None else None,
                     {'Content-Type': 'application/json'})
        response = conn.getresponse()
        body = response.read()
        status, headers = response.status, dict(response.getheaders())
        conn.close()
        return status, headers, body

    @contextlib.contextmanager
    def upstream(self, status=200, body=None, delay=0):
        calls = []
        class Upstream(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_POST(self):
                calls.append((dict(self.headers), json.loads(self.rfile.read(int(self.headers['Content-Length'])))))
                time.sleep(delay)
                self.send_response(status)
                self.end_headers()
                try:
                    self.wfile.write(body if body is not None else json.dumps(dict(choices=[dict(
                        message=dict(content='recognized-secret'), finish_reason='stop')],
                        usage=dict(prompt_tokens=7, completion_tokens=9))).encode())
                except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                    pass
        with running(ThreadingHTTPServer(('127.0.0.1', 0), Upstream)) as server:
            yield 'http://127.0.0.1:{}/v1/chat/completions'.format(server.server_port), calls

    def test_defaults_and_invalid_config(self):
        self.assertEqual(load_config(environ={}).model, 'PaddleOCR-VL-1.6')
        for key, value in [('TIMEOUT', 'nan'), ('RETRIES', '-1'), ('MAX_CONCURRENCY', '1.5'),
                           ('MAX_IMAGE_BYTES', '0'), ('API_URL', 'invalid')]:
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.config(**{key: value})

    def test_live_success_payload_and_private_logs(self):
        with self.upstream() as (url, calls):
            config = self.config(API_URL=url, API_KEY='fictional-key')
            with running(create_server(config, port=0)) as server:
                with self.assertLogs('ocr.server', level='INFO') as logs:
                    status, headers, raw = self.request(server, data=page())
                result = json.loads(raw)
                self.assertEqual(status, 200)
                self.assertEqual(result['text'], 'recognized-secret')
                self.assertEqual(result['usage']['prompt_tokens'], 7)
                self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
                health = self.request(server, '/api/health')[2]
                self.assertNotIn(b'fictional-key', health)
                self.assertNotIn(b'api_key', health)
                self.assertNotIn('recognized-secret', str(logs.output))
                self.assertNotIn('fictional-key', str(logs.output))
            self.assertEqual(calls[0][0]['Authorization'], 'Bearer fictional-key')
            payload = calls[0][1]
            self.assertEqual(payload['messages'][0]['content'][1]['text'], 'OCR:')
            self.assertFalse(payload['stream'])
            self.assertEqual(payload['temperature'], 0)

    def test_finish_and_empty(self):
        for text, finish in [('hello', 'length'), (' \n', 'stop')]:
            body = json.dumps(dict(choices=[dict(message=dict(content=text), finish_reason=finish)])).encode()
            with self.upstream(body=body) as (url, calls):
                with running(create_server(self.config(API_URL=url), port=0)) as server:
                    result = json.loads(self.request(server, data=page())[2])
                    self.assertEqual(result['truncated'], finish == 'length')
                    self.assertEqual(result['empty'], not text.strip())
                    self.assertIsNone(result['usage'])

    def test_upstream_errors_and_retry_counts(self):
        for status, count, retryable in [(500, 1, True), (400, 1, False), (502, 2, True),
                                         (503, 2, True), (504, 2, True), (429, 1, True)]:
            with self.subTest(status=status), self.upstream(status, b'fictional-key' + b'x' * 400) as (url, calls):
                with self.assertRaises(ServiceError) as raised:
                    recognize(page(), len(PNG), self.config(API_URL=url, API_KEY='fictional-key'))
                error = raised.exception
                self.assertEqual(error.code, 'UPSTREAM_HTTP')
                self.assertEqual(error.retryable, retryable)
                self.assertNotIn('fictional-key', error.message)
                self.assertLessEqual(len(error.message.split(': ', 1)[1]), 300)
                self.assertEqual(len(calls), count)

    def test_timeout_no_retry(self):
        with self.upstream(delay=0.15) as (url, calls):
            with self.assertRaises(ServiceError) as raised:
                recognize(page(), len(PNG), self.config(API_URL=url, TIMEOUT=0.03))
            self.assertEqual(raised.exception.code, 'UPSTREAM_TIMEOUT')
            self.assertEqual(len(calls), 1)

    def test_connection_refused_retries_once(self):
        with socket.socket() as sock:
            sock.bind(('127.0.0.1', 0))
            port = sock.getsockname()[1]
        import urllib.request
        original = urllib.request.OpenerDirector.open
        attempts = []
        def counted(opener, *args, **kwargs):
            attempts.append(1)
            return original(opener, *args, **kwargs)
        with patch.object(urllib.request.OpenerDirector, 'open', counted):
            with self.assertRaises(ServiceError) as raised:
                recognize(page(), len(PNG), self.config(API_URL='http://127.0.0.1:{}'.format(port)))
        self.assertEqual(raised.exception.code, 'UPSTREAM_UNREACHABLE')
        self.assertEqual(len(attempts), 2)

    def test_bad_upstream_response(self):
        for body in [b'not json', b'{}', b'{"choices":[{"message":{"content":42}}]}']:
            with self.upstream(body=body) as (url, calls):
                with self.assertRaises(ServiceError) as raised:
                    recognize(page(), len(PNG), self.config(API_URL=url))
                self.assertEqual(raised.exception.code, 'UPSTREAM_BAD_RESPONSE')

    def test_validation(self):
        cases = [(dict(page(), image='invalid'), 'BAD_REQUEST'),
                 (dict(page(), image='data:image/png;base64,!!'), 'BAD_REQUEST'),
                 (page(raw=b'\xff\xd8\xff'), 'UNSUPPORTED_TYPE'),
                 (page(mime='gif'), 'UNSUPPORTED_TYPE'),
                 (dict(page(), page=0), 'BAD_REQUEST'), ({}, 'BAD_REQUEST')]
        for data, code in cases:
            with self.subTest(code=code), self.assertRaises(ServiceError) as raised:
                validate_page(data, self.config())
            self.assertEqual(raised.exception.code, code)
        with self.assertRaises(ServiceError) as raised:
            validate_page(page(), self.config(MAX_IMAGE_BYTES=4))
        self.assertEqual(raised.exception.code, 'TOO_LARGE')
        self.assertEqual(validate_page(page(raw=b'\xff\xd8\xff', mime='jpeg'), self.config()), 3)
        self.assertEqual(validate_page(page(raw=b'RIFF1234WEBP', mime='webp'), self.config()), 12)

    def test_not_configured_and_traversal(self):
        with running(create_server(self.config(), port=0)) as server:
            self.assertEqual(json.loads(self.request(server, data=page())[2])['error']['code'], 'NOT_CONFIGURED')
            for path in ['/../server/app.py', '/%2e%2e/', '/%2e%2e/server/app.py']:
                self.assertEqual(self.request(server, path)[0], 404)

    def test_mock_and_busy(self):
        with running(create_server(self.config(MAX_CONCURRENCY=1, QUEUE_WAIT=0.01), port=0, mock=True)) as server:
            self.assertEqual(json.loads(self.request(server, '/api/health')[2])['mode'], 'mock')
            for name, field in [('long.png', 'truncated'), ('blank.png', 'empty')]:
                self.assertTrue(json.loads(self.request(server, data=page(name))[2])[field])
            self.assertEqual(json.loads(self.request(server, data=page('fail.png'))[2])['error']['code'], 'UPSTREAM_TIMEOUT')
            entered = threading.Event()
            release = threading.Event()
            def blocked(*args):
                entered.set()
                release.wait(3)
                return 'mock', 'stop', None
            with patch('server.app.recognize', blocked):
                thread = threading.Thread(target=lambda: self.request(server, data=page()))
                thread.start()
                self.assertTrue(entered.wait(1))
                try:
                    response = self.request(server, data=page())
                    self.assertEqual(response[0], 429)
                    self.assertEqual(json.loads(response[2])['error']['code'], 'BUSY')
                finally:
                    release.set()
                    thread.join()


class AdditionalBoundaries(unittest.TestCase):
    config = BackendTest.config
    request = BackendTest.request

    def test_unsupported_method_security_header(self):
        with running(create_server(self.config(), port=0)) as server:
            conn = http.client.HTTPConnection('127.0.0.1', server.server_port)
            conn.request('DELETE', '/')
            response = conn.getresponse()
            header = response.getheader('X-Content-Type-Options')
            response.read()
            conn.close()
            self.assertEqual(header, 'nosniff')

    def test_blank_mock_is_empty_string(self):
        with patch('server.ocr_client.time.sleep'):
            self.assertEqual(recognize(page('blank.png'), 8, self.config(), True)[0], '')

    def test_body_limit_and_json_errors(self):
        with running(create_server(self.config(MAX_IMAGE_BYTES=4), port=0)) as server:
            self.assertEqual(self.request(server, data=page())[0], 413)
            conn = http.client.HTTPConnection('127.0.0.1', server.server_port)
            conn.request('POST', '/api/ocr/page', b'{' , {'Content-Type': 'application/json'})
            self.assertEqual(conn.getresponse().status, 400)
            conn.close()
            conn = http.client.HTTPConnection('127.0.0.1', server.server_port)
            conn.request('POST', '/api/ocr/page', b'', {'Content-Type': 'application/json', 'Content-Length': '65542'})
            self.assertEqual(conn.getresponse().status, 413)
            conn.close()

    def test_config_file_env_override(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'config.json'
            path.write_text('{"max_tokens": 55, "api_key":"file-key"}', encoding='utf-8')
            config = load_config(str(path), {'OCR_MAX_TOKENS': '66'})
            self.assertEqual(config.max_tokens, 66)
            self.assertEqual(config.api_key, 'file-key')
            for value in ['[]', '{', '{"timeout_seconds":true}']:
                path.write_text(value, encoding='utf-8')
                with self.assertRaises(ValueError):
                    load_config(str(path), {})

    def test_static_headers_and_internal(self):
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            Path(folder, 'index.html').write_text('<html></html>', encoding='utf-8')
            with running(create_server(self.config(), port=0, web_root=folder, mock=True)) as server:
                status, headers, body = self.request(server, '/')
                self.assertEqual(status, 200)
                self.assertIn('frame-ancestors', headers['Content-Security-Policy'])
                self.assertEqual(headers['Cache-Control'], 'no-cache')
                with patch('server.app.recognize', side_effect=RuntimeError('fictional-sensitive')):
                    with self.assertLogs('ocr.server', level='INFO') as logs:
                        status, headers, body = self.request(server, data=page())
                    self.assertEqual(status, 500)
                    self.assertEqual(json.loads(body)['error']['code'], 'INTERNAL')
                    self.assertNotIn('fictional-sensitive', str(logs.output))


if __name__ == '__main__':
    unittest.main()
