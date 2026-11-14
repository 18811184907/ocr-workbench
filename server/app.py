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
        '.jpeg': 'image/jpeg', '.svg': 'image/svg+xml'}
CSP = "default-src 'self'; img-src 'self' blob: data:; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"


def create_server(config, host='127.0.0.1', port=8765, mock=False, web_root=None):
    web = (Path(web_root) if web_root else ROOT / 'web').resolve()
    slots = threading.BoundedSemaphore(config.max_concurrency)

    class Handler(BaseHTTPRequestHandler):
        def end_headers(self):
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Content-Security-Policy', CSP)
            super().end_headers()

        def log_message(self, format, *args):
            pass  # HTTP paths and exception text can contain secrets.

        def send_body(self, status, body, mime='application/json'):
            self.send_response(status)
            self.send_header('Content-Type', mime)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-cache')
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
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
            started, code, size, data = time.monotonic(), 'INTERNAL', 0, {}
            try:
                if self.headers.get_content_type() != 'application/json':
                    raise ServiceError('BAD_REQUEST', '请求必须为 application/json', 400)
                try:
                    length = int(self.headers.get('Content-Length', ''))
                except ValueError as exc:
                    raise ServiceError('BAD_REQUEST', 'Content-Length 无效', 400) from exc
                if length < 0:
                    raise ServiceError('BAD_REQUEST', 'Content-Length 无效', 400)
                if length > int(config.max_image_bytes * 1.4) + 65536:
                    raise ServiceError('TOO_LARGE', '请求体超过大小限制', 413)
                self.connection.settimeout(config.timeout_seconds)
                try:
                    raw = self.rfile.read(length)
                    data = json.loads(raw)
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
                code = 'OK'
                self.send_json(200, dict(ok=True, text=text, finish_reason=finish,
                                        truncated=finish == 'length', empty=not text.strip(),
                                        latency_ms=int((time.monotonic() - started) * 1000),
                                        mode='mock' if mock else 'live', usage=usage))
            except ServiceError as exc:
                code = exc.code
                self.send_json(exc.status, exc.response())
            except (OSError, RuntimeError, ValueError, TypeError, OverflowError):
                code = 'INTERNAL'
                self.send_json(500, ServiceError(code, '服务内部错误', 500).response())
            finally:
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
    parser.add_argument('--config', default=str(ROOT / 'config.json'))
    parser.add_argument('--mock', action='store_true')
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()
    try:
        config = load_config(args.config)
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
