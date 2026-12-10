"""Isolated prototype E2E fixture: local accounts (SQLite or local MySQL) and mock OCR only."""
import copy
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from server import app, queue_worker, ocr_client
from server.db import Database
from server.config import load_config
from server.security import hash_password

original = ocr_client.recognize
attempts = {}
lock = threading.Lock()


class StubUpstream(BaseHTTPRequestHandler):
    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length', '0')))
        if self.path != '/v1/chat/completions':
            self.send_error(404)
            return
        valid = self.headers.get('Authorization') == 'Bearer proto-stub-key'
        payload = ({'choices': [{'message': {'content': '桩模型识别结果'},
                                 'finish_reason': 'stop'}]} if valid else
                   {'error': {'message': 'invalid api key'}})
        body = json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(200 if valid else 401)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


def recognize(data, size, config, mock=False):
    if not mock:
        raise RuntimeError('Prototype E2E must never use a real model')
    with lock:
        key = (data['filename'], data['page'])
        attempts[key] = attempts.get(key, 0) + 1
        attempt = attempts[key]
    if 'fail' in data['filename'] and attempt > 1:
        data = copy.copy(data)
        data['filename'] = data['filename'].replace('fail', 'recovered')
    return original(data, size, config, True)


if __name__ == '__main__':
    config_path = sys.argv[sys.argv.index('--config') + 1]
    with open(config_path, encoding='utf-8') as stream:
        config = json.load(stream)
    if config.get('mock') is not True:
        raise RuntimeError('mock:true required')
    stub = ThreadingHTTPServer(('127.0.0.1', 0), StubUpstream)
    threading.Thread(target=stub.serve_forever, daemon=True).start()
    stub_base = 'http://127.0.0.1:%s/v1' % stub.server_port
    Path(config['data_dir']).mkdir(parents=True, exist_ok=True)
    Path(config['data_dir'], 'stub-upstream.json').write_text(
        json.dumps({'base_url': stub_base}), encoding='utf-8')
    # 在实际传输入口限制地址，避免测试接口误访问真实服务。
    real_build_opener = ocr_client.build_opener

    def local_build_opener(*handlers):
        opener = real_build_opener(*handlers)
        real_open = opener.open

        def local_open(request, *args, **kwargs):
            address = request.full_url if hasattr(request, 'full_url') else request
            parsed = urlparse(address)
            if parsed.hostname != '127.0.0.1' or parsed.port != stub.server_port:
                raise RuntimeError('E2E upstream must be the local stub')
            return real_open(request, *args, **kwargs)

        opener.open = local_open
        return opener

    ocr_client.build_opener = local_build_opener
    # 按配置建库：db_backend=mysql 时测试账号也要写进 MySQL
    database = Database.from_config(load_config(config_path, environ={}))
    for username, role, password in [('protoadmin', 'admin', 'AdminTemp1234'),
                                     ('protooperator', 'operator', 'OperatorTemp1234')]:
        database.execute('INSERT INTO users(username,display_name,role,password_hash,'
                         'must_change_password,created_at) VALUES (?,?,?,?,1,?)',
                         (username, username, role, hash_password(password), '2026-11-18T00:00:00+00:00'))
    database.close()
    queue_worker.recognize = recognize
    app.main()
