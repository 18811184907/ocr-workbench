"""本机一轮完整压测：清空工作目录数据、建账号、起模拟模型和工作台（可选替代 nginx 的静态服务），
监控资源，跑负载，收尾。结果写在工作目录：run-<标签>.md（报告）、mon-<标签>.txt（资源）、load-<标签>.log。

    python qa/stress/run_round.py --tag A --users 100 --static
"""
import argparse
import os
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
APP = HERE.parents[1]
p = argparse.ArgumentParser()
p.add_argument('--work', default=str(HERE / 'results' / 'local'), help='工作目录，会清空其中的 data/')
p.add_argument('--tag', default='A', help='本轮标签，用于结果文件名')
p.add_argument('--users', type=int, default=100)
p.add_argument('--rounds', type=int, default=2, help='每人上传几份材料')
p.add_argument('--pages', type=int, default=3, help='每份几页')
p.add_argument('--concurrency', type=int, default=4, help='识别并发数')
p.add_argument('--latency', default='2.5,3.5', help='模拟模型每页耗时范围（秒）')
p.add_argument('--ramp', type=float, default=20, help='用户在多少秒内陆续进入')
p.add_argument('--wait', type=float, default=600, help='每份材料最多等识别多少秒')
p.add_argument('--static', action='store_true', help='资源文件由独立静态服务提供（模拟 nginx）')
p.add_argument('--port', type=int, default=8770)
p.add_argument('--model-port', type=int, default=9901)
p.add_argument('--static-port', type=int, default=8771)
a = p.parse_args()

py, work, tag = sys.executable, Path(a.work).resolve(), a.tag
# 子进程输出写成 UTF-8 文件，Windows 默认编码会把中文写乱。
env = dict(os.environ, PYTHONIOENCODING='utf-8')
low, high = a.latency.split(',')
shutil.rmtree(work / 'data', ignore_errors=True)
(work / 'creds.json').unlink(missing_ok=True)
subprocess.run([py, str(HERE / 'setup.py'), '--work', str(work), '--users', str(a.users),
                '--concurrency', str(a.concurrency), '--port', str(a.port),
                '--model-url', 'http://127.0.0.1:%d/v1/chat/completions' % a.model_port], check=True)
procs = [subprocess.Popen([py, str(HERE / 'fake_model.py'), str(a.model_port), low, high])]
log = open(work / ('server-%s.log' % tag), 'w', encoding='utf-8')
server = subprocess.Popen([py, '-m', 'server.app', '--config', str(work / 'config.json')], cwd=str(APP),
                          stdout=log, stderr=log, env=env)
procs.append(server)
if a.static:
    procs.append(subprocess.Popen([py, str(HERE / 'static_server.py'), str(a.static_port), str(APP / 'web')]))
for _ in range(60):
    try:
        urllib.request.urlopen('http://127.0.0.1:%d/api/health' % a.port, timeout=1)
        break
    except Exception:
        time.sleep(.5)
stop = work / ('stop-' + tag)
stop.unlink(missing_ok=True)
mon = subprocess.Popen([py, str(HERE / 'monitor.py'), str(server.pid), str(work / ('mon-%s.json' % tag)), str(stop),
                        str(a.model_port)], stdout=open(work / ('mon-%s.txt' % tag), 'w', encoding='utf-8'), env=env)
args = [py, str(HERE / 'load.py'), '--work', str(work), '--users', str(a.users), '--rounds', str(a.rounds),
        '--pages', str(a.pages), '--ramp', str(a.ramp), '--wait', str(a.wait), '--port', str(a.port),
        '--out', str(work / ('run-%s.md' % tag))]
if a.static:
    args += ['--static-port', str(a.static_port)]
try:
    subprocess.run(args, stdout=open(work / ('load-%s.log' % tag), 'w', encoding='utf-8'), stderr=subprocess.STDOUT,
                   env=env)
finally:
    stop.touch()
    mon.wait(10)
    for proc in procs:
        proc.terminate()
    for proc in procs:
        proc.wait(10)
print('第 %s 轮结束，报告：%s' % (tag, work / ('run-%s.md' % tag)))
