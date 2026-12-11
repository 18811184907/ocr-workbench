"""Multi-user HTTP entry point, including embedded Python bootstrap."""
import argparse
import errno
import json
from io import BytesIO
import logging
import re
import signal
import socket
import threading
import time
from http.cookies import SimpleCookie
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlsplit
import webbrowser

# Optional PDF wheels are shipped beside the application.  Keep this bootstrap
# before application imports so the embedded Python can discover ``lib``.
_APP_ROOT = Path(__file__).resolve().parent.parent
_OPTIONAL_LIB = _APP_ROOT / 'lib'
if _OPTIONAL_LIB.is_dir() and str(_OPTIONAL_LIB) not in sys.path:
    sys.path.insert(0, str(_OPTIONAL_LIB))

if __package__:
    from .api_clients import add_usage
    from .db import now
    from .config import load_config
    from .api import Application, route_exists
    from .categories import Categories
    from .ocr_client import ServiceError
    from .pdf_jobs import receive
else:
    import sys
    # 便携包的嵌入式 Python 受 ._pth 约束，需显式加入模块与包目录。
    _HERE = str(Path(__file__).resolve().parent)
    for _directory in (_HERE, str(Path(_HERE).parent)):
        if _directory not in sys.path:
            sys.path.insert(0, _directory)
    from server.api_clients import add_usage
    from server.categories import Categories
    from server.db import now
    from server.config import load_config
    from server.api import Application, route_exists
    from server.ocr_client import ServiceError
    from server.pdf_jobs import receive

ROOT = Path(__file__).resolve().parent.parent
LOG = logging.getLogger('ocr.server')
MIME = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8',
        '.mjs': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8',
        '.json': 'application/json', '.png': 'image/png', '.jpg': 'image/jpeg',
        '.jpeg': 'image/jpeg', '.svg': 'image/svg+xml', '.webp': 'image/webp',
        '.ico': 'image/x-icon', '.map': 'application/json', '.woff2': 'font/woff2',
        '.woff': 'font/woff', '.ttf': 'font/ttf'}
CSP = ("default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
       "worker-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'")


def shutdown_write_and_drain(connection, timeout=.1):
    """Preserve early responses when closing a peer with unread request bytes."""
    try:
        connection.shutdown(socket.SHUT_WR)
        deadline = time.monotonic() + timeout
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            connection.settimeout(remaining)
            if not connection.recv(65536):
                break
    except OSError:
        pass


def create_server(config, host=None, port=None, mock=None, web_root=None):
    if mock is not None:
        config.mock = mock
    web = (Path(web_root) if web_root else ROOT / 'web').resolve()

    class Handler(BaseHTTPRequestHandler):
        timeout = 30
        client_gone = False
        response_started = False

        def handle_one_request(self):
            source = self.rfile
            connection = self.connection
            class DeadlineReader:
                deadline = time.monotonic() + getattr(config, 'header_timeout_seconds', 15)

                def readline(self, limit=-1):
                    if self.deadline is None:
                        return source.readline(limit)
                    result = bytearray()
                    while limit < 0 or len(result) < limit:
                        remaining = self.deadline - time.monotonic()
                        if remaining <= 0:
                            raise socket.timeout()
                        connection.settimeout(remaining)
                        chunk = source.read1(1)
                        if not chunk:
                            break
                        result.extend(chunk)
                        if chunk == b'\n':
                            break
                    return bytes(result)

                def __getattr__(self, name):
                    return getattr(source, name)

            self.header_reader = DeadlineReader()
            self.rfile = self.header_reader
            try:
                super().handle_one_request()
            finally:
                self.rfile = source

        def parse_request(self):
            self.client_gone = self.response_started = False
            self.body_complete = False
            self.raw_lengths = []
            source, lengths = self.rfile, self.raw_lengths
            class HeaderReader:
                def readline(self, *args):
                    line = source.readline(*args)
                    if line.lower().startswith(b'content-length:'):
                        value = line.split(b':', 1)[1].rstrip(b'\r\n')
                        lengths.append(value[1:] if value.startswith(b' ') else value)
                    return line
            self.rfile = HeaderReader()
            try:
                return super().parse_request()
            finally:
                self.rfile = source
                self.header_reader.deadline = None
                self.connection.settimeout(self.timeout)

        def log_message(self, *args):
            pass

        def __getattr__(self, name):
            if name.startswith('do_'):
                return self.handle_request
            raise AttributeError(name)

        def end_headers(self):
            for key, value in [('X-Content-Type-Options', 'nosniff'), ('X-Frame-Options', 'DENY'),
                               ('Referrer-Policy', 'no-referrer'), ('Content-Security-Policy', CSP)]:
                self.send_header(key, value)
            super().end_headers()

        def send_body(self, status, body, mime='application/json', cache=None, cookie=None):
            if self.client_gone or self.response_started:
                return False
            self.response_started = True
            self.status_code = status
            try:
                self.send_response(status)
                self.send_header('Content-Type', mime)
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', cache or ('no-store' if urlsplit(self.path).path.startswith('/api/') else 'no-cache'))
                if getattr(self, 'retry_after', None) is not None:
                    self.send_header('Retry-After', str(self.retry_after))
                if cookie is not None:
                    value = 'ocr_sid={}; HttpOnly; SameSite=Strict; Path=/'.format(cookie)
                    if not cookie:
                        value += '; Max-Age=0'
                    if config.cookie_secure:
                        value += '; Secure'
                    self.send_header('Set-Cookie', value)
                self.close_connection = True
                self.send_header('Connection', 'close')
                self.end_headers()
                if self.command != 'HEAD':
                    self.wfile.write(body)
                # All early exits share the bounded close path: authentication,
                # CSRF, route/framing errors, body limits and read timeouts.
                unread = (not getattr(self, 'body_complete', False)
                          and (any(value.strip() != '0' for value in self.headers.get_all('Content-Length', []))
                               or self.headers.get('Transfer-Encoding')))
                if unread:
                    self.wfile.flush()
                    shutdown_write_and_drain(self.connection)
                return True
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                self.client_gone = True
                return False

        def send_json(self, status, value, cookie=None):
            return self.send_body(status, json.dumps(value, ensure_ascii=False).encode('utf-8'), cookie=cookie)

        def body_size(self):
            lengths = self.headers.get_all('Content-Length', [])
            if not lengths and not self.headers.get('Transfer-Encoding'):
                return 0
            value = lengths[0] if len(lengths) == 1 else ''
            if (not value or not value.isascii() or not value.isdigit() or len(value) > 16
                    or len(self.raw_lengths) != 1 or self.raw_lengths[0] != value.encode('ascii')
                    or self.headers.get('Transfer-Encoding')):
                raise ServiceError('BAD_REQUEST', 'Content-Length 无效', 400)
            return int(value)

        def body(self, image=False, limit=None, oversize_status=413):
            size = self.body_size()
            if limit is None:
                limit = config.max_image_bytes if image else 65536
            if size > limit:
                raise ServiceError('TOO_LARGE' if oversize_status == 413 else 'BAD_REQUEST',
                                   '请求体超过大小限制', oversize_status)
            deadline = time.monotonic() + getattr(config, 'body_timeout_seconds', 60)
            try:
                buffer, received = BytesIO(), 0
                while received < size:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise socket.timeout()
                    self.connection.settimeout(remaining)
                    chunk = self.rfile.read1(min(65536, size - received))
                    if not chunk:
                        break
                    buffer.write(chunk)
                    received += len(chunk)
                raw = buffer.getvalue()
                buffer.close()
            except socket.timeout:
                raise ServiceError('REQUEST_TIMEOUT', '请求体接收超时', 408)
            except OSError:
                raise ServiceError('BAD_REQUEST', '请求体未完整接收', 400)
            finally:
                self.connection.settimeout(self.timeout)
            if len(raw) != size:
                raise ServiceError('BAD_REQUEST', '请求体未完整接收', 400)
            self.body_complete = True
            if image:
                return {}, raw
            if not raw:
                return {}, b''
            if self.headers.get_content_type() != 'application/json':
                raise ServiceError('BAD_REQUEST', '请求必须为 application/json', 400)
            try:
                data = json.loads(raw)
                if not isinstance(data, dict):
                    raise ValueError()
                pending = [(data, 1)]
                while pending:
                    value, depth = pending.pop()
                    if depth > 64:
                        raise ValueError()
                    children = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
                    pending.extend((child, depth + 1) for child in children if isinstance(child, (dict, list)))
                return data, raw
            except (ValueError, UnicodeError, RecursionError):
                raise ServiceError('BAD_REQUEST', 'JSON 必须为有效对象', 400)

        def body_file(self):
            """Stream a whole PDF to disk (契约修订 20); the caller owns the returned upload."""
            size = self.body_size()
            limit = config.max_file_bytes
            if size > limit:
                raise ServiceError('TOO_LARGE', '文件超过大小限制', 413)
            idle = getattr(config, 'body_timeout_seconds', 60)

            def read(count):
                self.connection.settimeout(idle)  # idle limit per chunk, not for the whole file
                return self.rfile.read1(count)
            try:
                upload = receive(read, size, app.pdf.new_upload(), limit)
            except socket.timeout:
                raise ServiceError('REQUEST_TIMEOUT', '请求体接收超时', 408)
            except OSError:
                raise ServiceError('BAD_REQUEST', '请求体未完整接收', 400)
            finally:
                self.connection.settimeout(self.timeout)
            self.body_complete = True
            return upload

        def source_ip(self):
            ip = self.client_address[0]
            if config.trusted_proxy:
                ip = self.headers.get('X-Forwarded-For', ip).split(',')[0].strip()[:128]
            return ip

        def handle_v1(self, path):
            auth = self.headers.get_all('Authorization', [])
            day = now()[:10]
            try:
                client = app.admin.clients.authenticate(auth[0] if len(auth) == 1 else '')
            except ServiceError as exc:
                known = getattr(exc, 'attributed_client', None)
                if known:
                    self.api_username = 'api:' + known['name']
                    add_usage(app.db, known['id'], requests=1, failures=1, day=day)
                raise
            self.api_username = 'api:' + client['name']
            add_usage(app.db, client['id'], requests=1, day=day)
            try:
                ip = self.source_ip()
                app.admin.clients.authorize(client, ip)
                if not route_exists(self.command, path):
                    raise ServiceError('NOT_FOUND', '接口不存在', 404)
                self.body_size()
                submit = path == '/api/v1/jobs' and self.command == 'POST'
                mime = self.headers.get_content_type()
                image = submit and mime.startswith('image/')
                pdf = submit and mime == 'application/pdf'
                limit = 4096
                if submit:
                    if image:
                        limit = min(config.max_file_bytes, config.max_image_bytes)
                    else:
                        total = min(config.max_file_bytes, config.max_pages * config.max_image_bytes)
                        limit = 4 * ((total + 2) // 3) + 128 * config.max_pages + 65536
                if pdf:
                    data, raw = {}, self.body_file()
                else:
                    data, raw = self.body(image, limit) if self.command not in ('GET', 'HEAD') else ({}, b'')
                if mime == 'application/json':
                    raw = b''  # The parsed fields own the Base64 data during staging.
                method = 'GET' if self.command == 'HEAD' else self.command
                try:
                    result = app.v1_jobs.dispatch(method, self.path, data, raw, mime, client, ip)
                finally:
                    if pdf:
                        raw.discard()
            except Exception:
                add_usage(app.db, client['id'], failures=1, day=day)
                raise
            self.send_json(200, result)

        def handle_request(self):
            started, username = time.monotonic(), ''
            self.status_code = 500
            self.retry_after = None
            self.api_username = ''
            path = unquote(urlsplit(self.path).path)
            try:
                if server.stopping.is_set():
                    raise ServiceError('BUSY', '服务正在关闭', 503, True)
                if path.startswith('/api/v1/'):
                    self.handle_v1(urlsplit(self.path).path)
                elif path.startswith('/api/'):
                    if self.command not in ('GET', 'HEAD') and self.headers.get('X-OCR-Request') != '1':
                        raise ServiceError('CSRF', '缺少有效请求校验头', 403)
                    if not route_exists(self.command, urlsplit(self.path).path):
                        raise ServiceError('NOT_FOUND', '接口不存在', 404)
                    cookie = SimpleCookie()
                    try:
                        cookie.load(self.headers.get('Cookie', ''))
                    except Exception:
                        pass
                    sid = cookie['ocr_sid'].value if 'ocr_sid' in cookie else ''
                    public = path == '/api/health' or (path == '/api/auth/login' and self.command == 'POST')
                    size = self.body_size()
                    if public:
                        if size > 4096:
                            raise ServiceError('TOO_LARGE', '请求体超过大小限制', 413)
                    else:
                        try:
                            preauth = app.security.authenticate(sid)
                        except ServiceError:
                            if size > 4096:
                                raise ServiceError('TOO_LARGE', '请求体超过大小限制', 413)
                            raise
                        if preauth['must_change_password'] and not path.startswith('/api/auth/'):
                            raise ServiceError('PASSWORD_CHANGE_REQUIRED', '请先修改初始密码', 403)
                        username = preauth['username']
                    image = self.command == 'PUT' and path.endswith('/image')
                    material_json = path.startswith('/api/documents') and '/pages/' not in path
                    limit = 4096 if public else (256 * 1024 if material_json else None)
                    if not public and self.command == 'POST' and path.endswith('/region'):
                        limit = ((config.max_image_bytes + 2) // 3) * 4 + 65536
                    if not public and self.command == 'POST' and path.endswith('/split'):
                        limit = 4 * ((config.max_image_bytes + 2) // 3) * 4 + 65536
                    pdf_upload = (self.command == 'POST' and not public
                                  and re.fullmatch(r'/api/documents/\d+/pdf', path) is not None)
                    if pdf_upload:
                        data, raw = {}, self.body_file()
                    else:
                        data, raw = self.body(image, limit, 400 if material_json and not public else 413) \
                            if self.command not in ('GET', 'HEAD') else ({}, b'')
                    ip = self.source_ip()
                    try:
                        result, new_cookie, user = app.dispatch(self.command, self.path, data, raw,
                                                               self.headers.get_content_type(), sid, ip,
                                                               self.headers.get('User-Agent', ''))
                    finally:
                        if pdf_upload:
                            raw.discard()
                    username = user['username'] if user else ''
                    if isinstance(result, tuple):
                        status, body, mime = result
                        self.send_body(status, body, mime, cache='private, no-store')
                    else:
                        self.send_json(200, result, new_cookie)
                elif self.command in ('GET', 'HEAD'):
                    if '\\' in path or '..' in path.split('/') or '\x00' in path:
                        raise ServiceError('NOT_FOUND', '文件不存在', 404)
                    target = (web / (path.lstrip('/') or 'index.html')).resolve()
                    try:
                        target.relative_to(web)
                        body = target.read_bytes()
                    except (OSError, ValueError):
                        raise ServiceError('NOT_FOUND', '文件不存在', 404)
                    # 带 ?v= 的资源随版本号换地址，可长期缓存；2026-12-09 百人压测中进场高峰主要是取资源文件。
                    versioned = 'v' in parse_qs(urlsplit(self.path).query)
                    cache = ('no-cache' if target.name == 'index.html' else
                             'public, max-age=31536000, immutable' if versioned else 'public, max-age=3600')
                    self.send_body(200, body, MIME.get(target.suffix.lower(), 'application/octet-stream'), cache=cache)
                else:
                    raise ServiceError('NOT_FOUND', '接口不存在', 404)
            except ServiceError as exc:
                self.retry_after = getattr(exc, 'retry_after', None)
                value = exc.response()
                if hasattr(exc, 'document'):
                    value['document'] = exc.document
                self.send_json(exc.status, value)
            except Exception:
                self.send_json(500, ServiceError('INTERNAL', '服务内部错误', 500).response())
            finally:
                username = (self.api_username or username).replace('\r', '').replace('\n', '')
                safe_path = path.replace('\r', '').replace('\n', '')
                for secret in (config.api_key, getattr(config, 'mysql_password', '')):
                    if secret:
                        safe_path = safe_path.replace(secret, '***')
                        username = username.replace(secret, '***')
                safe_path = safe_path[:256]
                LOG.info('method=%s path=%s status=%s latency_ms=%s username=%s', self.command,
                         safe_path, self.status_code, int((time.monotonic() - started) * 1000), username)

        do_GET = do_POST = do_PUT = do_DELETE = do_HEAD = do_PATCH = do_OPTIONS = handle_request

    class Server(ThreadingHTTPServer):
        # Windows 上 SO_REUSEADDR 允许多个进程同时绑定同一端口，导致请求落到旧进程；只在非 Windows 平台开启复用。
        allow_reuse_address = sys.platform != 'win32'
        daemon_threads = True
        block_on_close = False
        # 等待接入的连接队列（标准库默认 5）。百人同时打开页面时队列溢出，连接被直接断开。
        # 只占内核少量内存；Linux 实际取值不超过 net.core.somaxconn（新内核默认 4096，老内核 128）。
        request_queue_size = 300

        def __init__(self, *args, **kwargs):
            self.connection_slots = threading.BoundedSemaphore(getattr(config, 'max_connections', 128))
            super().__init__(*args, **kwargs)

        def server_bind(self):
            if sys.platform == 'win32' and hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
                self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            super().server_bind()

        def process_request(self, request, client_address):
            if not self.connection_slots.acquire(blocking=False):
                try:
                    body = json.dumps(ServiceError('BUSY', '服务繁忙，请稍后重试', 503, True).response(),
                                      ensure_ascii=False).encode('utf-8')
                    request.setblocking(False)
                    request.sendall(('HTTP/1.1 503 Service Unavailable\r\nConnection: close\r\n'
                                     'Content-Type: application/json\r\nContent-Length: {}\r\n\r\n'
                                     .format(len(body))).encode('ascii') + body)
                except OSError:
                    pass
                finally:
                    self.shutdown_request(request)
                return
            try:
                super().process_request(request, client_address)
            except BaseException:
                self.connection_slots.release()
                raise

        def process_request_thread(self, request, client_address):
            try:
                super().process_request_thread(request, client_address)
            finally:
                self.connection_slots.release()

        def server_close(self):
            # 绑定端口失败时父类构造函数会调用本方法，此时下列属性尚未建立。
            if hasattr(self, 'stopping'):
                self.stopping.set()
            super().server_close()
            if hasattr(self, 'closed') and not self.closed:
                self.closed = True
                self.application.close()
        def handle_error(self, request, address):
            pass

    server = Server((host if host is not None else config.host, port if port is not None else config.port), Handler)
    server.stopping, server.closed = threading.Event(), False
    try:
        app = Application(config)
        config = app.config
    except Exception:
        ThreadingHTTPServer.server_close(server)
        raise
    server.application = app
    for name in ('db', 'security', 'worker', 'storage'):
        setattr(server, name, getattr(app, name))
    return server


def main():
    parser = argparse.ArgumentParser(description='OCR workbench server')
    parser.add_argument('--host')
    parser.add_argument('--port', type=int)
    parser.add_argument('--config')
    parser.add_argument('--mock', action='store_true', default=None)
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()
    try:
        config = load_config(args.config)
    except ValueError as exc:
        parser.error(str(exc))
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    try:
        server = create_server(config, args.host, args.port, args.mock)
    except OSError as exc:
        if exc.errno in (errno.EADDRINUSE, errno.EACCES, getattr(errno, 'WSAEADDRINUSE', 10048)) or getattr(exc, 'winerror', None) in (10048, 10013):
            print('启动失败：无法监听 {}:{}（{}）。端口可能已被其他程序占用，请关闭占用程序或修改配置中的 port。'.format(
                args.host or config.host, args.port or config.port, exc.strerror or exc), file=sys.stderr)
        else:
            print('启动失败：{}'.format(exc), file=sys.stderr)
        return 2
    # 契约修订 24：正式启动时补建预置九类材料（只执行一次；测试直接建服务，不走这里）。
    if getattr(config, 'seed_categories', True):
        try:
            result = Categories(server.application.config).seed_presets()
            if result and result['created']:
                logging.getLogger('ocr.server').info('category presets created: %s', len(result['created']))
        except Exception:
            logging.getLogger('ocr.server').exception('category presets failed')
    import os
    pidfile = Path(config.data_dir) / 'server.pid'
    pidfile.write_text(json.dumps(dict(pid=os.getpid(), host=server.server_address[0], port=server.server_port)), encoding='utf-8')
    def stop(signum, frame):
        server.stopping.set()
        threading.Thread(target=server.shutdown, daemon=True).start()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, stop)
    if args.open:
        webbrowser.open('http://{}:{}/'.format(server.server_address[0], server.server_port))
    try:
        server.serve_forever()
    finally:
        server.server_close()
        try:
            pidfile.unlink()
        except FileNotFoundError:
            pass


if __name__ == '__main__':
    raise SystemExit(main())
