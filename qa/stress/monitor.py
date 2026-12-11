"""每 2 秒记录工作台进程 CPU、内存、线程数和模拟模型在途数，直到 stop 文件出现。需要 psutil。

    python qa/stress/monitor.py <工作台进程号> <输出 json> <stop 文件> [模拟模型端口]
"""
import json
import sys
import time
import urllib.request
from pathlib import Path

try:
    import psutil
except ImportError:
    sys.exit('未安装 psutil，跳过资源监控')

proc = psutil.Process(int(sys.argv[1]))
out, stop = Path(sys.argv[2]), Path(sys.argv[3])
model = 'http://127.0.0.1:%s/' % (sys.argv[4] if len(sys.argv) > 4 else '9901')
rows = []
proc.cpu_percent()
while not stop.exists():
    time.sleep(2)
    try:
        m = json.loads(urllib.request.urlopen(model, timeout=2).read())
    except Exception:
        m = {}
    rows.append(dict(t=time.time(), cpu=proc.cpu_percent(), rss=proc.memory_info().rss / 2**20,
                     threads=proc.num_threads(), model_inflight=m.get('inflight'), model_total=m.get('total')))
out.write_text(json.dumps(rows), encoding='utf-8')
if rows:
    print('CPU 峰值 %.0f%%（单核=100%%）均值 %.0f%%；内存峰值 %.0f MB；线程峰值 %d；模型同时在途峰值 %s；模型调用 %s 次' % (
        max(r['cpu'] for r in rows), sum(r['cpu'] for r in rows) / len(rows), max(r['rss'] for r in rows),
        max(r['threads'] for r in rows), max((r['model_inflight'] or 0) for r in rows), rows[-1]['model_total']))
