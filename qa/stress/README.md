# 压测脚本

模拟多人同时使用工作台，测登录、上传、等识别、校对、导出全流程在高峰期的响应和出错情况。脚本不属于后端，不由 `server/` 导入，也不进安装包。

依赖：Python 3.8 及以上，Pillow（生成模拟页图）；psutil 可选（资源监控，缺了只跳过监控）。

## 文件

| 文件 | 作用 |
|---|---|
| `run_round.py` | 本机一轮完整压测：建账号、起模拟模型和工作台、监控、跑负载、收尾 |
| `setup.py` | 建压测数据目录、配置和 N 个经办人账号，口令随机生成，只写进工作目录的 `creds.json` |
| `load.py` | N 个虚拟用户按浏览器节奏操作；轮询和重试规则与前端一致 |
| `fake_model.py` | 模拟识别服务，每页按设定耗时返回固定文本，`GET /` 返回同时在途数 |
| `static_server.py` | 代替 nginx 提供 `web/` 资源文件（仅本机压测用） |
| `monitor.py` | 每 2 秒记录工作台进程的 CPU、内存、线程数和模型在途数 |

结果默认写到 `qa/stress/results/`，该目录不入版本库。

## 本机压测

```bash
# 100 人，每人 2 份 × 3 页，资源文件走独立静态服务（模拟 nginx）
python qa/stress/run_round.py --tag A --users 100 --static
# 对照：资源文件也由工作台进程提供
python qa/stress/run_round.py --tag B --users 100
```

常用参数：`--rounds` 每人几份、`--pages` 每份几页、`--concurrency` 识别并发数、`--latency 2.5,3.5` 模拟模型每页耗时、`--ramp` 用户在多少秒内陆续进入、`--wait` 每份最多等多久。

每轮在工作目录留下：

- `run-<标签>.md`：各类请求的次数、中位、P95、最大耗时、状态码、重试次数；材料完成数、上传耗时、等识别耗时
- `run-<标签>.md.raw.json`：原始数据
- `mon-<标签>.txt`：CPU、内存、线程峰值，模型同时在途峰值
- `server-<标签>.log`、`load-<标签>.log`：日志

## 行内服务器压测

目的是确认资源文件交给 nginx 后高峰不再变慢，并实测单块显卡的识别速度。只在压测专用实例上做，不要用正式数据目录。

1. **测工作台本身**（识别用模拟模型，排除显卡因素）：
   ```bash
   python qa/stress/fake_model.py 9901 2.5 3.5 &
   python qa/stress/setup.py --work /tmp/ocr-stress --users 100 --port 8770
   python -m server.app --config /tmp/ocr-stress/config.json &
   # nginx 按 deploy/nginx.conf.example 配一个指向 8770 的站点，root 指向本仓库 web/
   python qa/stress/load.py --work /tmp/ocr-stress --host 127.0.0.1 --port <nginx 端口> --users 100
   ```
2. **测显卡识别速度**：`setup.py --model-url` 指向真实识别服务，`--concurrency` 依次取 2、4、6、8，各跑一轮，看"传完到全部识别完"的耗时和模型同时在途数，找到再加并发也不再变快的点。
3. 压完删掉 `/tmp/ocr-stress`，里面有压测账号口令。

## 怎么看结果

- **静态、登录、列表类请求**的 P95 应在 1 秒内。明显变慢说明工作台进程忙不过来，先确认资源文件是否已交给 nginx。
- **"每次状态码"出现 503** 表示连接数满被拒，前端会自动重试；"最终结果"仍是 200 就是用户无感，最终也是 503 才算失败。
- **"传完到全部识别完"** 主要由模型速度和识别并发决定。工作台按人轮流出页，一个人传大文件不会卡住别人。

2026-12-10 本机 100 人压测（资源文件走独立静态服务，模拟模型每页 2.5–3.5 秒）：0 错误，进入高峰时最慢请求 1.3 秒；600 页的识别等待由模型吞吐决定。
