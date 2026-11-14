# 任务 V2 返工-后端与部署（安全审查 + 衔接审查）

工作目录 `e:\大模型\OCR\ocr-app`。先读 `AGENTS.md`、`docs/CONTRACT-v2.md`（**第 7 节修订 3 是本轮新增规格**）、`.dispatch/v2-backend.progress.md`。当前检查点提交 `d86850d` 之后 Claude 改过 `server/api.py`、`server/queue_worker.py`、`server/tests/test_v2.py`（修订 2：取消含 waiting 页、未上传页重试回到 waiting），保留不要回退。

## 必修（每条补测试；文件:行号为审查时位置，仅供定位）

### 高
1. **登录在全局写锁内算 PBKDF2**（`security.py:95-102,162-164`、`db.py:78-83`）：锁外读用户并验证哈希，只在短事务里写失败计数/登录成功信息；改密同理。
2. **鉴权前读取整个请求体**（`app.py:158` 先 body、`api.py:68` 才鉴权）：先按 Cookie 校验会话（及 CSRF 头），通过后再读 body；未登录（含登录接口）请求体上限 4 KB，超出 413。
3. **region 与队列共用槽位，可饿死批量识别**（`queue_worker.py:56-76`、`api.py:94-106`）：按修订 3 实现每用户 1 个、总并发 `max_region_concurrency` 独立信号量；上游错误只返回固定中文提示（`ocr_client.py:103` 的上游原文不得透出），详情仅记 `last_error.code`。
4. **识别线程遇异常永久退出**（`queue_worker.py:78-117`）：`run` 循环内 `except Exception` 记日志（不含正文），当前页置 `failed`（`error_code='INTERNAL'`）或在数据库锁定类错误时重新入队，线程继续。加测试：模拟 `finish` 抛 `sqlite3.OperationalError` 后 worker 仍能处理下一页。
5. **版本号语义**（衔接审查第 2 条）：按修订 3 调整所有递增点（`queue_worker.py:136-137`、`api.py:205`、`documents.py:151` 等），并加测试：识别进行中用旧材料 version 改类别成功。
6. **核对放行**（衔接审查第 5 条，`api.py:175-176`）：按修订 3。

### 中
7. **审计灌爆与输入上限**（`documents.py:132-140`）：按修订 3 的输入上限校验 fields/checklist；审计 detail 中字段名截断 64。
8. **配额与磁盘保护**：按修订 3（`QUOTA_EXCEEDED`、`DISK_FULL`），配置键写入 `config.py` 与 `config.example.json`。
9. **历史查询全量加载后分页**（`api.py:254-261`）：SQL 聚合页状态做 `recognition` 过滤，`COUNT(*)` + `LIMIT/OFFSET` 分页；`q` 中 `%`、`_`、`\` 用 `ESCAPE` 转义。加 1000 份材料的性能测试（单次查询 < 0.5 s）。
10. **审计 view_history_document**（`api.py:139-154`）：按修订 3（仅管理员看他人，含页图，10 分钟去重）。
11. **restore 丢失权限**（`manage.py:238-273`）：`os.umask(0o027)`；恢复后数据目录 0750、库与图片 0640；以 root 运行时 chown 为配置/数据目录原属主。
12. **备份长时间持有写锁**（`manage.py:88-111`）：数据库改用 `sqlite3.Connection.backup()` 分批（`pages=256`）在线拷贝，不持 `BEGIN IMMEDIATE`；备份期间通过数据目录下的锁文件让清理线程跳过本轮，避免图片在打包时被删。
13. **清理持锁删文件、空审计**（`retention.py:15-36`）：先查出待删列表，事务外删文件，再批量更新；删除数为 0 时不写审计。
14. **健康检查**：按修订 3。

### 低
15. **登录节流与时序**（`security.py:99-109`）：按修订 3（每 IP 每分钟 20 次失败、锁定分支 dummy 哈希）。
16. **改密**（`security.py:160-167`）：拒绝新旧相同；旧密码错误计入失败次数并适用锁定。
17. **慢连接与线程数**（`app.py:47`）：请求体读取设整体时限（默认 60 s）；并发处理线程上限（配置 `max_connections`=64，超出直接 503 并关闭）。

### 部署（`deploy/**`、`build-linux.*`）
18. `install.sh`：去掉 `--api-key`，改 `--api-key-file`（并检查该文件与 `--admin-password-file` 不是其他用户可读，否则拒绝）或交互输入；新增 `--behind-proxy`，同时设 `cookie_secure=true`、`trusted_proxy=true`。
19. `manage.py check`：监听为回环且 `cookie_secure=false` 时输出警告（提示经 HTTPS 反代时应打开）；`host` 为 `0.0.0.0` 时提示建议经 nginx。
20. `nginx.conf.example`：`client_max_body_size 24m`；加 `limit_req_zone`（登录接口 10r/m、其余 20r/s burst）、`client_body_timeout 60s`、`server_tokens off`。
21. `ocr-workbench.service`：加 `CapabilityBoundingSet=`、`PrivateDevices=yes`、`RestrictNamespaces=yes`、`ProtectKernelModules=yes`、`LockPersonality=yes`、`SystemCallFilter=@system-service`（`MemoryDenyWriteExecute` 不加，避免影响 Python）；install.sh 按 systemd 版本裁剪不支持的项（CentOS 7 的 219）。
22. `deploy/README.md` 同步更新（反代模式、配额、节流、`--api-key-file`），plain-writing check formal error 清零。

## 完成定义

1. `python -m unittest discover -s server/tests` 在 Python 3.12 与便携包 3.8 均全部通过；`deploy/test_deploy.py` 通过；所有 `.sh` 通过 `bash -n` 与 `--dry-run`。
2. 每条必修项有对应测试或可执行检查。
3. 所有含中文的文件通过 AGENTS.md 的 `???` 自检。
4. 每 3 步追加 `.dispatch/v2-fix-backend.progress.md`，裁决写「裁决：决定；理由；错了代价」；契约问题写在回话里，不改 `docs/`。
5. 回话只写结论、改动文件:行号、测试结果、裁决、契约问题、遗留。

## 文件归属

- 可写：`server/**`、`deploy/**`、`build-linux.sh`、`build-linux.ps1`、`config.example.json`。
- 禁碰：`web/**`（另一执行者在改）、`docs/**`、`AGENTS.md`、`README.md`、`.dispatch/` 下说明文件、上级目录。

## 边界

只用标准库；不联网；测试不连真实模型。
