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

PNG = b'\x89PNG\r\n\x1a\ntest'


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

    def test_live_transport_success_payload(self):
        with self.upstream() as (url, calls):
            text, finish, usage = recognize(page(), len(PNG), self.config(API_URL=url, API_KEY='fictional-key'))
        self.assertEqual((text, finish), ('recognized-secret', 'stop'))
        self.assertEqual(usage['prompt_tokens'], 7)
        self.assertEqual(calls[0][0]['Authorization'], 'Bearer fictional-key')
        payload = calls[0][1]
        self.assertEqual(payload['messages'][0]['content'][1]['text'], 'OCR:')
        self.assertEqual(payload['temperature'], 0)
        self.assertFalse(payload['stream'])

    def test_transport_finish_and_empty(self):
        for text, finish in [('hello', 'length'), (' \n', 'stop')]:
            body = json.dumps(dict(choices=[dict(message=dict(content=text), finish_reason=finish)])).encode()
            with self.upstream(body=body) as (url, _):
                self.assertEqual(recognize(page(), len(PNG), self.config(API_URL=url)), (text, finish, None))

    def test_mock_filename_outcomes(self):
        with patch('server.ocr_client.time.sleep'):
            self.assertEqual(recognize(page('long.png'), len(PNG), self.config(), True)[1], 'length')
            self.assertEqual(recognize(page('blank.png'), len(PNG), self.config(), True)[0], '')
            with self.assertRaises(ServiceError) as raised:
                recognize(page('fail.png'), len(PNG), self.config(), True)
            self.assertEqual(raised.exception.code, 'UPSTREAM_TIMEOUT')



    def test_upstream_errors_and_retry_counts(self):
        for status, count, retryable in [(500, 2, True), (400, 1, False), (502, 2, True),
                                         (503, 2, True), (504, 2, True), (429, 2, True)]:
            with self.subTest(status=status), self.upstream(status, b'fictional-key' + b'x' * 400) as (url, calls):
                with self.assertRaises(ServiceError) as raised:
                    recognize(page(), len(PNG), self.config(API_URL=url, API_KEY='fictional-key'))
                error = raised.exception
                self.assertEqual(error.code, 'UPSTREAM_HTTP')
                self.assertEqual(error.retryable, retryable)
                self.assertNotIn('fictional-key', error.message)
                self.assertEqual(error.message, '识别失败，请重试或联系管理员')
                self.assertNotIn('x' * 10, error.message)
                self.assertEqual(len(calls), count)

    def test_retry_after_seconds_only_and_capped(self):
        from types import SimpleNamespace
        from server.ocr_client import _retry_after
        make = lambda value: SimpleNamespace(headers={} if value is None else {'Retry-After': value})
        self.assertEqual([_retry_after(make(v)) for v in ('3', '120', 'Wed, 21 Oct 2026 07:28:00 GMT', None)],
                         [3, 30, None, None])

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




class AdditionalBoundaries(unittest.TestCase):
    config = BackendTest.config
    request = BackendTest.request


    def test_blank_mock_is_empty_string(self):
        with patch('server.ocr_client.time.sleep'):
            self.assertEqual(recognize(page('blank.png'), 8, self.config(), True)[0], '')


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



if __name__ == '__main__':
    unittest.main()
