# 任务：安全复核遗留修复（后端与部署）

工作目录 `e:\大模型\OCR\ocr-app`。先读 `AGENTS.md`、`docs/CONTRACT-v2.md`（第 2 节、第 7 节修订 3–5）、`.dispatch/v2-fix-backend.md`（上一轮清单）。当前提交 `2e44a41`，后端 106 项、前端 184 项、浏览器走查 59 项全部通过，收尾时必须仍全部通过。

## 必修（每条补测试或可执行检查；行号为复核时位置）

### 中
1. **登录节流非原子**（`security.py:104-118`、`app.py:241`）：检查与记录合并为一次持锁操作（并发 64 个失败请求最多放行 20 个，写测试）；过期桶清理改为按时间间隔（如每 60 秒一次）；IPv6 地址按 /64 归并计数。
2. **密码 stdin 编码**（`manage.py:71`）：改为 `sys.stdin.buffer.readline()` 后按 `utf-8-sig` 解码，失败再用 `locale.getpreferredencoding()` 回退；去掉行尾 `\r\n`。测试：带 UTF-8 BOM 的字节流、含中文的密码、CRLF 结尾。
3. **慢请求头耗尽连接槽**（`app.py:65,277-306`）：请求头读取设整体截止（默认 15 秒，超时关闭）；超出 `max_connections` 时直接关闭或只写一次 503 不做排空，避免拖慢接受线程；`max_connections` 默认提高到 128。`deploy/README.md` 明确「生产必须经 nginx，不要直接监听 0.0.0.0」。

### 低
4. **锁类错误无退避重新入队**（`queue_worker.py:105-122`）：指数退避（0.5 s 起、最长 10 s），同一页连续 5 次后置 `failed/INTERNAL`；该分支写 `recognize_failed` 审计（detail 只含错误码）。
5. **维护锁健壮性**（`maintenance.py:79-91`、`manage.py:80`）：持锁期间每 60 秒 touch 属主文件作心跳，残留判定改为「心跳超过 10 分钟未更新或 pid 不存在」；写 `owner.json` 失败时 `rmdir` 回滚；释放时捕获 `ValueError`。
6. **代理配置一致性检查**（`manage.py:293-296`、`install.sh:155`）：`check` 在 `trusted_proxy=true` 且 `host` 非回环时报错（失败）；在 `host` 为回环且 `trusted_proxy=false` 时提示「若经 nginx 访问，所有用户将共用 127.0.0.1 计数，请加 --behind-proxy」。Windows 下监听套接字设 `SO_EXCLUSIVEADDRUSE`（`socket` 模块有该常量时）。
7. **restore 属主**（`manage.py:235-238`）：数据目录不存在时，属主取配置中的服务账号（默认 `ocr`，可由 `--owner` 指定），而不是配置目录属主；以 root 运行且账号不存在时报错退出。
8. **上传在全局写事务内写盘、读体上限过宽**（`api.py:239-256`、`app.py:229`）：文件先写到数据目录下临时文件（事务外，含 fsync），校验通过后在短事务里更新库并原子 rename，失败清理临时文件；磁盘剩余检查把本次文件大小计入。已登录请求默认读体上限收紧到 64 KB，仅 `PUT .../image` 与 `POST .../region` 放宽到图片上限，材料级 JSON 保持 256 KB。
9. **历史与分页边界**（`api.py:297-310`、`admin_api.py:14-21`）：聚合子查询限定在筛选后的材料 id 内；`page` 超过 100000 返回 400；JSON 解析捕获 `RecursionError`（以及深度超过 64 层）返回 400。
10. **端口占用误报**（`app.py:360`）：仅对 `EADDRINUSE`/`WSAEADDRINUSE`/`EACCES` 显示端口提示，其余 `OSError` 原样报告「启动失败：<原因>」。
11. **install.sh 密钥文件**（`install.sh`、`common.sh`）：`--api-key-file` 在已有配置时也生效（更新 `api_key` 字段，保持文件权限 0640 root:ocr）；读取时去掉 `\r`。`deploy/test_deploy.py` 补对应检查。
12. **契约同步**：修订 4 已写入契约，无需再改；若本轮行为与契约第 7 节有出入，写在回话「契约问题」中，不改 `docs/`。

## 完成定义

1. `python -m unittest discover -s server/tests`（3.12）通过；便携 3.8：`dist/OCR-Workbench/runtime/python.exe -c "import sys;sys.path.insert(0,'.');from server.verify import main;sys.exit(main())"` 通过；`python deploy/test_deploy.py` 通过；所有 `.sh` 通过 `bash -n` 与 `--dry-run`；`node web/tests/verify.cjs` 仍通过。
2. 所有含中文的文件通过 AGENTS.md 的 `???` 自检；`deploy/README.md` plain-writing formal error 0。
3. 每 3 步追加 `.dispatch/v2-fix2.progress.md`，裁决写「裁决：决定；理由；错了代价」。
4. 回话只写结论、改动文件:行号、测试结果、裁决、契约问题、遗留。

## 文件归属

- 可写：`server/**`、`deploy/**`、`config.example.json`。
- 禁碰：`web/**`、`docs/**`、`AGENTS.md`、`README.md`、`.dispatch/` 下说明文件、上级目录。

## 边界

只用标准库；不联网；不连真实模型。
