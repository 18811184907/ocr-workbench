"""模拟 OpenAI 兼容识别服务：每次请求按设定耗时返回固定文本，记录同时在途数。"""
import json, random, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

LOW, HIGH = float(sys.argv[2]), float(sys.argv[3])
lock = threading.Lock(); state = dict(inflight=0, peak=0, total=0)
TEXT = '# 模拟材料\n\n' + ''.join('第%d条 虚构条款内容，编号%d，金额%d元，期限%d个月。\n' % (
    i, i * 37 % 101, i * 1234 % 9973, i % 36 + 1) for i in range(1, 41))


class H(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = json.dumps(state).encode(); self.send_response(200)
        self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)

    def do_POST(self):
        self.rfile.read(int(self.headers.get('Content-Length', 0)))
        with lock:
            state['inflight'] += 1; state['total'] += 1; state['peak'] = max(state['peak'], state['inflight'])
        time.sleep(random.uniform(LOW, HIGH))
        with lock:
            state['inflight'] -= 1
        body = json.dumps(dict(choices=[dict(message=dict(content=TEXT), finish_reason='stop')],
                               usage=dict(completion_tokens=600))).encode()
        self.send_response(200); self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body))); self.end_headers(); self.wfile.write(body)


ThreadingHTTPServer.daemon_threads = True
ThreadingHTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()
