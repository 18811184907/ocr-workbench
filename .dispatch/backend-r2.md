# 返工：后端健壮性（backend 第 2 轮）

工作目录 `e:\大模型\OCR\ocr-app`。契约仍以 `docs/CONTRACT.md` 为准（不得修改）。Claude 派审查员审过 `server/`，以下问题需要修复，每条都补对应测试。

## 必修

1. **[HIGH] 排队请求占内存**（`server/app.py:99-111`、`server/ocr_client.py:39-50`）：嵌入式运行时是 32 位，单个 15MB 图片请求峰值约 100MB，而 `validate_page` 在 `slots.acquire` 之前执行，排队请求不限数量。修法：增加「在途请求」上限（等于 `max_concurrency * 2`，超过直接返回 BUSY 429，并在读取请求体之前判断）；解码前用 `len(encoded)*3//4` 预判大小，超限直接 TOO_LARGE；解码后及时 `del` 原始 body、JSON 对象中的 base64 字符串等大对象。
2. **[HIGH] 上游异常漏捕**（`ocr_client.py:94-101`、`app.py:120`）：`http.client.HTTPException`（IncompleteRead、BadStatusLine、RemoteDisconnected 等）不是 OSError，当前未捕获，线程抛异常，客户端收不到 JSON。修法：`ocr_client` 中捕获 `http.client.HTTPException` 并映射为 UPSTREAM_BAD_RESPONSE（retryable true）；`do_POST` 末尾加 `except Exception` 兜底：`LOG.exception` 后返回 INTERNAL 500（不回显堆栈）。测试：假上游声明 `Content-Length: 100` 只发 10 字节后关连接 → 返回 502 JSON。
3. **[MEDIUM] 客户端断开**（`app.py:47-56`、`112-122`）：把 `send_response` 到 `wfile.write` 整段包进一个 try，吞掉 BrokenPipeError、ConnectionResetError、ConnectionAbortedError，日志结果码记 `CLIENT_GONE`，不要误记 INTERNAL，也不要再发第二个响应。
4. **[MEDIUM] 早期错误被 RST**（`app.py:87-96`）：返回 413/400/415/429 前，限量丢弃已到达的请求体（最多读 1MB、最多 0.5 秒），并加 `Connection: close`。
5. **[MEDIUM] `--config` 显式指定但文件不存在**（`config.py:19`）：用户显式传入时启动报错退出（中文提示），默认路径不存在时才静默用默认值。
6. **[LOW] `Content-Length` 解析**（`app.py:90`）：只接受纯数字（`isdigit()`），`1_0`、`+5`、带空格 → 400。
7. **[LOW] 重试范围**：仅连接阶段失败（`ConnectionRefusedError`、DNS 解析失败、`URLError` 包装的连接错误）与 502/503/504 重试，重试前等待 1 秒；请求已发出后的 reset 不重试，直接 UPSTREAM_UNREACHABLE。
8. **[LOW] 启动脚本**：`start.cmd`、`start-mock.cmd` 转为 CRLF；新增 `.gitattributes` 写 `*.cmd text eol=crlf`；`runtime\python.exe` 不存在时先 `where python`，找不到则中文提示「未找到 Python，请使用便携包或安装 Python 3.8 以上版本」并 `pause` 退出。
9. **[LOW] GET 连接**设 `timeout = 30` 秒；MIME 补 `.webp`、`.ico`、`.map`。

## 约束

- 只改 `server/`、`start.cmd`、`start-mock.cmd`、`.gitattributes`（新建）。禁碰 `web/`（另一位执行者正在改）、`docs/`、`.dispatch/` 下说明文件、上级目录。
- 保持 Python 3.8 兼容（嵌入式 3.8.10 已由 Claude 实测可运行；`app.py` 开头的 sys.path 处理不要删）。
- 不访问真实模型地址。

## 完成定义

- `python -m unittest discover -s server/tests -v` 全部通过，新增测试覆盖第 1–6 条。
- 每 3 步追加 `.dispatch/backend.progress.md`「第 2 轮」小节，裁决写「裁决：决定；理由；错了代价」。
- 回话只写结论、改动文件:行号、测试结果、裁决、遗留问题，不贴源码。
