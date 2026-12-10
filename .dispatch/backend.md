# 任务：OCR 后端服务（backend）

工作目录 `e:\大模型\OCR\ocr-app`。先读 `docs/CONTRACT.md`（接口契约，必须严格遵守，不得修改）和上一级 `../test_ocr.py`（已验证可用的模型调用写法）、`../银行OCR通用识别工具需求说明书_初稿.md`。

## 目标

用 Python 标准库写一个本地服务：提供 `web/` 静态页面，并把浏览器逐页提交的图片转发给行内 PaddleOCR-VL-1.6（OpenAI 兼容接口），返回契约规定的结果和错误码。必须能在 Python 3.8 下运行。

## 产出文件（只能写这些）

- `server/app.py`：入口，参数解析、`ThreadingHTTPServer`、路由、静态文件、`--open` 时用 webbrowser 打开页面。
- `server/ocr_client.py`：上游调用、重试、响应解析、错误分类（可拆更多 `server/*.py` 模块）。
- `server/config.py`：配置加载（config.json + 环境变量，环境变量优先，数值校验，非法值报清楚的错误并退出）。
- `server/tests/test_*.py`：unittest 测试（不要依赖 pytest）。用本地起的假上游 HTTP 服务测，不连真实地址。
- `config.example.json`：示例配置，api_url 填 `http://139.9.0.234:30201/v1/chat/completions`，api_key 留空。
- `start.cmd`：Windows 双击启动。优先用同目录 `runtime\python.exe`，否则用 PATH 中的 `python`；带 `--open`；退出前 `pause`。另写 `start-mock.cmd` 带 `--mock --open`。
- `.gitignore`：忽略 `config.json`、`__pycache__/`、`*.log`、`runtime/`、`dist/`、`.dispatch/*.out.md`。

禁碰：`web/` 下所有文件、`docs/`、`.dispatch/` 下的说明文件、上一级目录任何文件。

## 完成定义

1. `python -m unittest discover -s server/tests -v` 全部通过。至少覆盖：成功返回；finish_reason=length → truncated；空文本 → empty；上游超时 → UPSTREAM_TIMEOUT；连接拒绝 → UPSTREAM_UNREACHABLE 且按配置重试一次；上游 500 → UPSTREAM_HTTP retryable；上游 400 → 不重试；上游返回非 JSON → UPSTREAM_BAD_RESPONSE；data URL 非法 / 类型不符（声明 png 实为 jpeg 文件头）/ 超限；未配置 api_url → NOT_CONFIGURED；mock 模式三种特殊文件名；静态文件目录穿越（`/../server/app.py`、`/%2e%2e/`）返回 404；health 不含 api_key；日志里不出现识别文本和密钥（用 assertLogs 或捕获 handler 检查）；并发槽位耗尽 → BUSY（可把 queue_wait 设很小）。
2. 用本机 Python 3.12 运行测试通过；另外用 `py -3.8` 若存在则也跑一遍，不存在就在代码层面自查不使用 3.9+ 语法与库函数（如 `str.removeprefix`、`functools.cache`、`zoneinfo`、内置泛型运行时下标），并在回话里说明做了哪种。
3. `python server/app.py --mock --port 8799` 能启动，`GET /api/health` 返回 mode=mock；起服务验证后关掉进程。`web/` 可能还没写好，静态首页 404 不算失败，但若 `web/index.html` 存在要能返回。
4. 代码无 `print` 调试输出（启动时打印一行访问地址可用 logging）；只捕获预期异常；`raise ... from`。

## 实现要点

- 上游请求用 `urllib.request`，超时取配置；带 `Authorization: Bearer <key>`（有 key 时）。
- 解析：`choices[0].message.content` 必须是 str；`finish_reason` 透传；`usage` 取 prompt_tokens/completion_tokens。
- 上游错误正文回显前截断 300 字符，并把 api_key 字符串替换为 `***`。
- 并发用 `threading.BoundedSemaphore(max_concurrency)`，`acquire(timeout=queue_wait_seconds)` 失败返回 BUSY。
- 文件头校验：PNG `\x89PNG`，JPEG `\xff\xd8\xff`，WebP `RIFF....WEBP`。
- 日志写到控制台和 `logs/ocr-server.log`（RotatingFileHandler，1MB×3）。
- 静态文件 MIME 显式映射 .html/.js/.css/.json/.png/.jpg/.svg/.mjs，`Cache-Control: no-cache`。

## 边界与回话

- 不访问真实模型地址，不联网安装依赖。
- 每完成 3 步写 `.dispatch/backend.progress.md`。自定取舍写「裁决：决定；理由；错了代价」。
- 最终回话只写：结论、文件清单（文件:行号指向关键函数）、测试命令及输出摘要、Python 3.8 兼容性说明、裁决列表、遗留问题。不贴源码。
