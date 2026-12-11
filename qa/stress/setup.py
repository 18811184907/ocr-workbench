"""建压测用的数据目录、配置和 N 个经办人账号；口令随机生成，只写入工作目录的 creds.json。

只在压测专用的实例上用，不要指向正式数据目录：
    python qa/stress/setup.py --work qa/stress/results/r1 --users 100 --concurrency 4
"""
import argparse
import json
import secrets
import sys
from pathlib import Path

APP = Path(__file__).resolve().parents[2]
p = argparse.ArgumentParser()
p.add_argument('--work', required=True, help='压测工作目录（数据、配置、口令文件都放这里）')
p.add_argument('--users', type=int, default=100)
p.add_argument('--concurrency', type=int, default=4, help='识别并发数 max_concurrency')
p.add_argument('--port', type=int, default=8770, help='工作台端口')
p.add_argument('--model-url', default='http://127.0.0.1:9901/v1/chat/completions',
               help='识别服务地址，默认指向 fake_model.py')
a = p.parse_args()

sys.path.insert(0, str(APP))
from server.config import load_config  # noqa: E402
from server.db import Database  # noqa: E402
from server.security import Security  # noqa: E402

work = Path(a.work).resolve()
data = work / 'data'
data.mkdir(parents=True, exist_ok=True)
cfg = dict(api_url=a.model_url, api_key='fake', model='fake', data_dir=str(data), host='127.0.0.1',
           port=a.port, max_concurrency=a.concurrency, seed_categories=True, classify_enabled=False,
           min_free_disk_mb=200)
(work / 'config.json').write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding='utf-8')
config = load_config(str(work / 'config.json'))
db = Database.from_config(config)
security = Security(db, config)
# 重复执行时沿用上次口令，已建的账号仍能登录。
saved = work / 'creds.json'
password = (json.loads(saved.read_text(encoding='utf-8'))['password'] if saved.exists()
            else 'Stress' + secrets.token_hex(6) + '9a')
users = []
for n in range(a.users):
    name = 'u%03d' % n
    if not db.one('SELECT id FROM users WHERE username=?', (name,)):
        security.create_user(name, '压测%03d' % n, 'operator', password=password, must_change=False)
    users.append(name)
(work / 'creds.json').write_text(json.dumps(dict(password=password, users=users)), encoding='utf-8')
print('已建 %d 个压测账号，配置 %s' % (len(users), work / 'config.json'))
