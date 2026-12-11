"""N 个虚拟用户按浏览器节奏使用工作台：载入页面、登录、建材料、传页、轮询、看原件、改文字、确认、导出。

轮询节奏与前端一致：有进度 2 秒一查，连续没变化逐步放到 10 秒；材料列表 5 秒到 15 秒。
重试规则与 web/api.js 一致：503 任何方法重试，网络错误只对 GET 和上传页重试。
    python qa/stress/load.py --work qa/stress/results/r1 --users 100
对行内服务器（经 nginx）压测时加 --host <地址> --port <nginx 端口>，口令文件用 --creds 指定。
"""
import argparse, io, json, random, re, statistics, threading, time, http.client
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image, ImageDraw

p = argparse.ArgumentParser()
p.add_argument('--work', required=True); p.add_argument('--users', type=int, default=100)
p.add_argument('--host', default='127.0.0.1'); p.add_argument('--creds', help='默认 <work>/creds.json')
p.add_argument('--rounds', type=int, default=2); p.add_argument('--pages', type=int, default=3)
p.add_argument('--ramp', type=float, default=20); p.add_argument('--port', type=int, default=8770)
p.add_argument('--out'); p.add_argument('--static-port', type=int, default=0); p.add_argument('--retry', type=int, default=1); p.add_argument('--wait', type=float, default=1200)
a = p.parse_args()
work = Path(a.work); creds = json.loads(Path(a.creds or work / 'creds.json').read_text(encoding='utf-8'))
HOST = a.host
stats = defaultdict(list); codes = defaultdict(lambda: defaultdict(int)); errors = defaultdict(int)
flow = []; lock = threading.Lock()
retries = defaultdict(int); final = defaultdict(lambda: defaultdict(int))

def make_images(n=6):
    out = []
    for k in range(n):
        img = Image.new('RGB', (1810, 2560), 'white'); d = ImageDraw.Draw(img)
        rnd = random.Random(k)
        for y in range(120, 2450, 36):
            x = 120
            while x < 1690:
                w = rnd.randint(20, 120); d.rectangle([x, y, x + w, y + 18], fill=(rnd.randint(0, 60),) * 3); x += w + 14
        buf = io.BytesIO(); img.save(buf, 'JPEG', quality=85); out.append(buf.getvalue())
    return out
IMAGES = make_images()

def once(name, method, path, data, headers, port=None):
    t = time.monotonic(); status = 0; payload = b''; setc = None
    try:
        c = http.client.HTTPConnection(HOST, port or a.port, timeout=120)
        c.request(method, path, body=data, headers=headers)
        r = c.getresponse(); payload = r.read(); status = r.status; setc = r.getheader('Set-Cookie'); c.close()
    except Exception as e:
        with lock: errors[name + ':' + type(e).__name__] += 1
    with lock:
        stats[name].append(time.monotonic() - t); codes[name][status] += 1
    return status, payload, setc

def call(name, method, path, body=None, cookie=None, mime='application/json', raw=False):
    headers = {'X-OCR-Request': '1'}
    if cookie: headers['Cookie'] = 'ocr_sid=' + cookie
    data = None
    if body is not None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        headers['Content-Type'] = mime
    api = path.startswith('/api/'); upload = path.endswith('/image') and method == 'PUT'
    retried_net = False
    for attempt in range(3):
        status, payload, setc = once(name, method, path, data, headers)
        if not api or not a.retry:
            break
        if upload and retried_net and status == 409:
            status, payload = 200, b'{"ok": true, "page": {}}'
            break
        busy = status == 503
        net = status == 0 and (method == 'GET' or upload)
        if attempt == 2 or not (busy or net):
            break
        retried_net = retried_net or net
        with lock: retries[name] += 1
        time.sleep((1, 2)[attempt] + random.random() * .5)
    with lock: final[name][status] += 1
    if raw: return status, payload, setc
    try: return status, json.loads(payload or b'{}'), setc
    except ValueError: return status, {}, setc

def assets():
    s, html, _ = call('静态:index', 'GET', '/', raw=True)
    refs = re.findall(r'(?:src|href)="([^"#:]+)"', html.decode('utf-8', 'ignore'))
    with ThreadPoolExecutor(6) as pool:
        list(pool.map(lambda r: once('静态:资源', 'GET', '/' + r.lstrip('/'), None, {}, a.static_port or None), refs))

def user(n):
    time.sleep(a.ramp * n / a.users)
    name = creds['users'][n]
    assets()
    s, body, setc = call('登录', 'POST', '/api/auth/login', dict(username=name, password=creds['password']))
    if s != 200 or not setc:
        with lock: errors['登录失败:%s' % s] += 1
        return
    sid = re.search(r'ocr_sid=([^;]*)', setc).group(1)
    for path, label in (('/api/auth/me', '会话'), ('/api/categories', '类别列表'),
                        ('/api/batches/current', '当前批次'), ('/api/documents?page=1', '材料列表')):
        call(label, 'GET', path, cookie=sid)
    for r in range(a.rounds):
        t0 = time.monotonic()
        s, body, _ = call('新建材料', 'POST', '/api/documents',
                          dict(name='压测-%s-%d.pdf' % (name, r), category='未分类', page_count=a.pages), cookie=sid)
        if s != 200:
            with lock: errors['新建失败:%s:%s' % (s, body.get('error', {}).get('code'))] += 1
            continue
        doc = body['document']; did = doc['id']
        for pg in range(1, a.pages + 1):
            s, b, _ = call('上传页图', 'PUT', '/api/documents/%d/pages/%d/image' % (did, pg),
                           random.choice(IMAGES), cookie=sid, mime='image/jpeg')
            if s != 200:
                with lock: errors['上传失败:%s:%s' % (s, b.get('error', {}).get('code'))] += 1
        t_up = time.monotonic(); final = None
        delay, list_delay, next_list, key = 2.0, 5.0, t_up + 5, None
        while time.monotonic() - t_up < a.wait:
            time.sleep(delay)
            s, b, _ = call('轮询材料', 'GET', '/api/documents/%d' % did, cookie=sid)
            new_key = [x['status'] for x in b['document']['pages']] if s == 200 else key
            changed, key = new_key != key, new_key
            delay = 2.0 if changed else min(10.0, delay * 1.5)
            if time.monotonic() >= next_list:
                call('轮询列表', 'GET', '/api/documents?page=1', cookie=sid)
                list_delay = 5.0 if changed else min(15.0, list_delay * 1.5)
                next_list = time.monotonic() + list_delay
            if s == 200:
                pages = b['document']['pages']
                if all(x['status'] not in ('waiting', 'queued', 'recognizing') for x in pages):
                    final = b['document']; break
        t_done = time.monotonic()
        rec = dict(user=name, round=r, upload=t_up - t0, recognize=t_done - t_up, statuses=None)
        if final is None:
            rec['statuses'] = 'timeout'
            with lock: flow.append(rec)
            continue
        rec['statuses'] = ','.join(sorted(x['status'] + ('' if not x.get('error_code') else ':' + x['error_code']) for x in final['pages']))
        with lock: flow.append(rec)
        for x in final['pages']:
            call('查看原件', 'GET', '/api/pages/%d/image' % x['id'], cookie=sid, raw=True)
        first = final['pages'][0]
        if first['status'] == 'done':
            time.sleep(random.uniform(3, 8))  # 校对思考
            s, b, _ = call('保存文字', 'PUT', '/api/documents/%d/pages/1/text' % did,
                           dict(version=first['version'], text=(first.get('text') or '') + '\n人工补充一行'), cookie=sid)
            s, b, _ = call('读取材料', 'GET', '/api/documents/%d' % did, cookie=sid)
            if s == 200:
                d = b['document']
                s, b, _ = call('确认校对', 'POST', '/api/documents/%d/review' % did,
                               dict(version=d['version'], acknowledged_warnings=False), cookie=sid)
                if s != 200:
                    with lock: errors['确认失败:%s:%s' % (s, b.get('error', {}).get('code'))] += 1
            call('导出', 'POST', '/api/documents/%d/export' % did, dict(format='txt', masked=False), cookie=sid)
        time.sleep(random.uniform(2, 6))
    call('退出', 'POST', '/api/auth/logout', {}, cookie=sid)

def pct(v, q): v = sorted(v); return v[min(len(v) - 1, int(round(q * (len(v) - 1))))]
started = time.monotonic()
threads = [threading.Thread(target=user, args=(n,)) for n in range(a.users)]
for t in threads: t.start()
for t in threads: t.join()
total = time.monotonic() - started
if a.out: Path(a.out + '.raw.json').write_text(json.dumps(dict(stats=stats, codes=codes, final=final, retries=retries, errors=errors, flow=flow, total=total), ensure_ascii=False), encoding='utf-8')
lines = ['总耗时 %.0f 秒，虚拟用户 %d，每人 %d 份 × %d 页' % (total, a.users, a.rounds, a.pages), '',
         '| 请求 | 次数 | 中位 ms | P95 ms | 最大 ms | 每次状态码 | 重试 | 最终结果 |', '|---|---:|---:|---:|---:|---|---:|---|']
for k, v in stats.items():
    lines.append('| %s | %d | %.0f | %.0f | %.0f | %s | %d | %s |' % (k, len(v), statistics.median(v) * 1000, pct(v, .95) * 1000,
                 max(v) * 1000, ' '.join('%s×%d' % kv for kv in sorted(codes[k].items())), retries[k],
                 ' '.join('%s×%d' % kv for kv in sorted(final[k].items()))))
lines += ['', '错误：' + (json.dumps(errors, ensure_ascii=False) if errors else '无')]
st = defaultdict(int)
for f in flow:
    for s in (f['statuses'] or '').split(','): st[s] += 1
rec_t = [f['recognize'] for f in flow if f['statuses'] != 'timeout']
up_t = [f['upload'] for f in flow]
lines += ['材料完成 %d 份；页状态：%s' % (len(flow), json.dumps(st, ensure_ascii=False)),
          ('上传 %d 页耗时 中位 %%.1f 秒 / P95 %%.1f / 最大 %%.1f' % a.pages) % (statistics.median(up_t), pct(up_t, .95), max(up_t)),
          '传完到全部识别完 中位 %.0f 秒 / P95 %.0f / 最大 %.0f' % (statistics.median(rec_t), pct(rec_t, .95), max(rec_t))]
text = '\n'.join(lines); print(text)
if a.out: Path(a.out).write_text(text + '\n', encoding='utf-8')
