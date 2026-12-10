# 接口契约（前后端共同遵守，只由 Claude 修改）

## 运行约束

- 后端只用 Python 标准库，必须兼容 Python 3.8（便携包内置 3.8 嵌入式运行时，无 pip）。不用 3.9+ 语法：不用 `list[str]` 形式的运行时注解（可加 `from __future__ import annotations`）、不用 `match`、不用 `str.removeprefix`、不用海象以外的新特性。
- 前端无构建步骤，classic `<script>`，兼容 Chrome/Edge 80+。不引用任何外网资源。PDF 渲染用已放好的 `web/vendor/pdfjs/pdf.min.js` 与 `pdf.worker.min.js`（pdf.js 3.11.174 legacy，全局变量 `pdfjsLib`）。
- 启动：`python server/app.py [--host 127.0.0.1] [--port 8765] [--config config.json] [--mock] [--open]`。后端同时在 `/` 提供 `web/` 静态文件。

## 识别流程

浏览器负责把材料变成逐页图片：图片文件为 1 页；PDF 用 pdf.js 逐页渲染成 PNG/JPEG。每页单独调用 `POST /api/ocr/page`。后端把该页转发到 OpenAI 兼容接口（与 `../test_ocr.py` 相同的请求格式：`messages[0].content = [image_url(data URL), text "OCR:"]`，`temperature 0`，`stream false`）。

## GET /api/health

```json
{"ok": true, "mode": "live", "model": "PaddleOCR-VL-1.6", "upstream_configured": true,
 "limits": {"max_image_bytes": 15728640, "max_pages": 100, "max_file_bytes": 52428800},
 "version": "1.0.0"}
```

`mode` 为 `live` 或 `mock`。不得返回接口地址中的密钥或 `api_key`。

## POST /api/ocr/page

请求（`Content-Type: application/json`，请求体上限 = max_image_bytes 的 1.4 倍 + 64KB）：

```json
{"image": "data:image/png;base64,....", "filename": "合同.pdf", "page": 1, "pages": 3, "request_id": "uuid"}
```

`image` 只接受 `data:image/png|jpeg|webp;base64,`。成功：

```json
{"ok": true, "text": "...", "finish_reason": "stop", "truncated": false, "empty": false,
 "latency_ms": 5321, "mode": "live", "usage": {"prompt_tokens": 0, "completion_tokens": 0}}
```

- `truncated` = `finish_reason == "length"`；`empty` = 去空白后文本为空。两者都是成功响应，由前端标为「不完整」或「空结果」，不得当作完整成功。
- `usage` 上游没给时为 `null`。

失败（HTTP 状态码见括号）：

```json
{"ok": false, "error": {"code": "UPSTREAM_TIMEOUT", "message": "模型服务 180 秒内未返回结果", "retryable": true}}
```

| code | HTTP | retryable | 场景 |
|---|---|---|---|
| BAD_REQUEST | 400 | false | JSON 无效、字段缺失、data URL 格式错、base64 解码失败 |
| UNSUPPORTED_TYPE | 415 | false | 非 png/jpeg/webp，或解码后文件头与声明类型不符 |
| TOO_LARGE | 413 | false | 图片字节或请求体超限 |
| BUSY | 429 | true | 并发槽位等待超时 |
| NOT_CONFIGURED | 503 | false | live 模式未配置接口地址 |
| UPSTREAM_TIMEOUT | 504 | true | 上游超时 |
| UPSTREAM_UNREACHABLE | 502 | true | 连接失败、DNS 失败 |
| UPSTREAM_HTTP | 502 | 上游 5xx/429 为 true，其余 false | 上游返回非 2xx；message 附上游状态码，正文最多 300 字符且去掉密钥 |
| UPSTREAM_BAD_RESPONSE | 502 | true | 上游 JSON 无效或无 `choices[0].message.content` 字符串 |
| INTERNAL | 500 | false | 其他未预期错误（记录日志，不回显堆栈） |

## 配置

`config.json`（可选，示例 `config.example.json`）与环境变量，环境变量优先：

| 键 | 环境变量 | 默认 |
|---|---|---|
| api_url | OCR_API_URL | 空（未配置） |
| api_key | OCR_API_KEY | 空 |
| model | OCR_MODEL | PaddleOCR-VL-1.6 |
| prompt | OCR_PROMPT | OCR: |
| max_tokens | OCR_MAX_TOKENS | 4096 |
| timeout_seconds | OCR_TIMEOUT | 180 |
| max_concurrency | OCR_MAX_CONCURRENCY | 2 |
| queue_wait_seconds | OCR_QUEUE_WAIT | 300 |
| max_image_bytes | OCR_MAX_IMAGE_BYTES | 15728640 |
| upstream_retries | OCR_RETRIES | 1（仅连接失败、上游 502/503/504 重试，超时不重试） |

`--mock` 不调上游：等待 0.3–1.2 秒，返回以 `【模拟识别结果，非模型输出】` 开头的文本，含文件名、页码和图片字节数；文件名含 `fail` 时返回 UPSTREAM_TIMEOUT，含 `long` 时返回 `truncated: true`，含 `blank` 时返回空文本。

## 日志与安全

- 日志只记时间、request_id、文件名、页码、图片字节数、耗时、结果码；不记识别文本、图片内容和密钥。
- 默认只监听 127.0.0.1。静态文件禁止目录穿越，只服务 `web/` 内文件。
- 所有响应加 `X-Content-Type-Options: nosniff`；HTML 加 CSP：`default-src 'self'; img-src 'self' blob: data:; worker-src 'self' blob:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'`。
