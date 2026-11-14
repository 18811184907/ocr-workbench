"""Local OCR HTTP entry point (Python 3.8+)."""
import argparse
import json
import logging
from logging.handlers import RotatingFileHandler
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import threading
import time
from urllib.parse import unquote, urlsplit
import webbrowser

if __package__:
    from .config import load_config
    from .ocr_client import ServiceError, recognize, validate_page
else:
    import sys
    # 便携包的嵌入式 Python 受 ._pth 约束，不会自动把脚本目录加入导入路径。
    _HERE = str(Path(__file__).resolve().parent)
    if _HERE not in sys.path:
        sys.path.insert(0, _HERE)
    from config import load_config
    from ocr_client import ServiceError, recognize, validate_page

ROOT = Path(__file__).resolve().parent.parent
LOG = logging.getLogger('ocr.server')
MIME = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
        '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
        '.json': 'application/json', '.png': 'image/png', '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg', '.svg': 'image/svg+xml',
        '.webp': 'image/webp', '.ico': 'image/x-icon', '.map': 'application/json',
        '.woff2': 'font/woff2', '.woff': 'font/woff', '.ttf': 'font/ttf'}
CSP = "default-src 'self'; img-src 'self' blob: data:; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"


def create_server(config, host='127.0.0.1', port=8765, mock=False, web_root=None):
    web = (Path(web_root) if web_root else ROOT / 'web').resolve()
    slots = threading.BoundedSemaphore(config.max_concurrency)

    inflight = threading.BoundedSemaphore(config.max_concurrency * 2)

    class Handler(BaseHTTPRequestHandler):
        timeout = 30
        client_gone = False
        response_started = False

        def parse_request(self):
            self.client_gone = False
            self.response_started = False
            self.raw_lengths = []
            source = self.rfile
            lengths = self.raw_lengths

            class HeaderReader:
                def readline(self, *args):
                    line = source.readline(*args)
                    if line.lower().startswith(b'content-length:'):
                        value = line.split(b':', 1)[1].rstrip(b'\r\n')
                        if value.startswith(b' '):
                            value = value[1:]
                        lengths.append(value)
                    return line

            self.rfile = HeaderReader()
            try:
                return super().parse_request()
            finally:
                self.rfile = source

        def end_headers(self):
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', CSP)
            super().end_headers()

        def log_message(self, format, *args):
            pass  # HTTP paths and exception text can contain secrets.

        def send_body(self, status, body, mime='application/json'):
            if self.client_gone or self.response_started:
                return False
            self.response_started = True
            try:
                self.send_response(status)
                self.send_header('Content-Type', mime)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-cache')
                if self.close_connection:
                    self.send_header('Connection', 'close')
                self.end_headers()
                self.wfile.write(body)
                return True
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.client_gone = True
                self.close_connection = True
                return False

        def discard_body(self):
            # Bound both buffered reads and socket waits on rejected requests.
            self.close_connection = True
            deadline = time.monotonic() + 0.5
            remaining = 1048576
            try:
                while remaining and time.monotonic() < deadline:
                    self.connection.settimeout(max(0.001, deadline - time.monotonic()))
                    chunk = self.rfile.read1(min(65536, remaining))
                    if not chunk:
                        break
                    remaining -= len(chunk)
            except OSError:
                pass

        def send_json(self, status, value):
            self.send_body(status, json.dumps(value, ensure_ascii=False).encode('utf-8'))

        def do_GET(self):
            path = unquote(urlsplit(self.path).path)
            if path == '/api/health':
                self.send_json(200, dict(ok=True, mode='mock' if mock else 'live',
                                        model=config.model, upstream_configured=bool(config.api_url),
                                        limits=dict(max_image_bytes=config.max_image_bytes, max_pages=100,
                                                    max_file_bytes=52428800), version='1.0.0'))
                return
            if '\\' in path or '..' in path.split('/') or '\x00' in path:
                self.send_body(404, b'Not found', 'text/plain')
                return
            target = (web / (path.lstrip('/') or 'index.html')).resolve()
            try:
                target.relative_to(web)
                body = target.read_bytes()
            except (ValueError, OSError):
                self.send_body(404, b'Not found', 'text/plain')
                return
            self.send_body(200, body, MIME.get(target.suffix.lower(), 'application/octet-stream'))

        def do_POST(self):
            if self.path != '/api/ocr/page':
                self.send_body(404, b'Not found', 'text/plain')
                return
            admitted = False
            body_read = False
            started, code, size, data = time.monotonic(), 'INTERNAL', 0, {}
            try:
                admitted = inflight.acquire(blocking=False)
                if not admitted:
                    raise ServiceError('BUSY', '识别服务繁忙，请稍后重试', 429, True)
                if self.headers.get_content_type() != 'application/json':
                    raise ServiceError('BAD_REQUEST', '请求必须为 application/json', 400)
                lengths = self.headers.get_all('Content-Length', [])
                length_text = lengths[0] if len(lengths) == 1 else ''
                if (not length_text.isascii() or not length_text.isdigit() or
                        len(self.raw_lengths) != 1 or
                        self.raw_lengths[0] != length_text.encode('ascii')):
                    raise ServiceError('BAD_REQUEST', 'Content-Length 无效', 400)
                length = int(length_text)
                if length > int(config.max_image_bytes * 1.4) + 65536:
                    raise ServiceError('TOO_LARGE', '请求体超过大小限制', 413)
                self.connection.settimeout(config.timeout_seconds)
                try:
                    raw = self.rfile.read(length)
                    body_read = True
                    try:
                        data = json.loads(raw)
                    finally:
                        del raw
                except (ValueError, UnicodeError) as exc:
                    raise ServiceError('BAD_REQUEST', 'JSON 无效', 400) from exc
                except (TimeoutError, OSError) as exc:
                    raise ServiceError('BAD_REQUEST', '请求体未完整接收', 400) from exc
                size = validate_page(data, config)
                if not slots.acquire(timeout=config.queue_wait_seconds):
                    raise ServiceError('BUSY', '识别服务繁忙，请稍后重试', 429, True)
                try:
                    text, finish, usage = recognize(data, size, config, mock)
                finally:
                    slots.release()
                    data.pop('image', None)
                code = 'OK'
                self.send_json(200, dict(ok=True, text=text, finish_reason=finish,
                                        truncated=finish == 'length', empty=not text.strip(),
                                        latency_ms=int((time.monotonic() - started) * 1000),
                                        mode='mock' if mock else 'live', usage=usage))
            except ServiceError as exc:
                code = exc.code
                if exc.status in (400, 413, 415, 429):
                    if not body_read:
                        self.discard_body()
                    self.close_connection = True
                self.send_json(exc.status, exc.response())
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.client_gone = True
                code = 'CLIENT_GONE'
            except Exception:
                code = 'INTERNAL'
                LOG.exception('Unhandled request failure', exc_info=(RuntimeError, RuntimeError('internal failure'), None))
                self.send_json(500, ServiceError(code, '服务内部错误', 500).response())
            finally:
                if admitted:
                    inflight.release()
                if isinstance(data, dict):
                    data.pop('image', None)
                if self.client_gone:
                    code = 'CLIENT_GONE'
                def safe(value):
                    value = str(value)
                    if config.api_key:
                        value = value.replace(config.api_key, '***')
                    return value[:200].replace('\r', '').replace('\n', '')
                metadata = data if isinstance(data, dict) else {}
                LOG.info('request_id=%s filename=%s page=%s bytes=%s latency_ms=%s code=%s',
                         safe(metadata.get('request_id', '')), safe(metadata.get('filename', '')),
                         safe(metadata.get('page', '')), size,
                         int((time.monotonic() - started) * 1000), code)

    return ThreadingHTTPServer((host, port), Handler)


def main():
    parser = argparse.ArgumentParser(description='Local OCR server')
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--config', default=None)
    parser.add_argument('--mock', action='store_true')
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()
    try:
        default_path = ROOT / 'config.json'
        config_path = args.config
        if config_path is None and default_path.exists():
            config_path = str(default_path)
        config = load_config(config_path)
    except ValueError as exc:
        parser.error(str(exc))
    (ROOT / 'logs').mkdir(exist_ok=True)
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s', handlers=[
        logging.StreamHandler(), RotatingFileHandler(str(ROOT / 'logs/ocr-server.log'),
                                                     maxBytes=1048576, backupCount=3, encoding='utf-8')])
    server = create_server(config, args.host, args.port, args.mock)
    url = 'http://{}:{}/'.format(args.host, server.server_port)
    LOG.info('访问地址 %s', url)
    if args.open:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
