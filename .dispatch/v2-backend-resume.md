# 续做：V2-backend（上次进程中断）

上一次执行在中途被中断，工作区里保留了你已写的代码和 `.dispatch/v2-backend.progress.md`。请：

1. 先读 `.dispatch/v2-backend.progress.md` 与 `git status`、`git diff`，弄清已完成和未完成的部分；不要推倒重来。
2. 契约有修订：读 `docs/CONTRACT-v2.md` 第 7 节「修订记录」。修订 1：`PageDetail` 增加 `model_text`；新增 `PUT /documents/{id}/order` 调整页序与审计动作 `page_reorder`。
3. 然后按原派发说明（下文全文）完成全部目标与完成定义。其他两路执行者也在同时续做，文件归属不变。

补充：当前 `server/tests` 有 1 个失败、10 个错误（包括旧测试用错误的路径调用 `server/app.py`，在中文路径下失败），收尾时必须全部通过。

---

# 任务 V2-后端：存储、账号、识别队列、历史、管理接口

工作目录 `e:\大模型\OCR\ocr-app`。先读 `AGENTS.md`（编码规则强制）、**`docs/CONTRACT-v2.md`（本任务的唯一规格）**、`docs/CONTRACT.md`（v1，错误码与模型调用沿用），再读现有 `server/app.py`、`server/config.py`、`server/ocr_client.py` 与 `server/tests/`。

## 目标

把后端从「无状态代理」升级为契约 v2 描述的多用户系统，仍只用 Python 标准库，兼容 Python 3.8（Windows 便携包里的 3.8 嵌入式运行时也要能跑，`server/app.py` 开头的 sys.path 处理保留，并扩展到新模块）。

建议模块划分（可调整，保持单文件不超过约 500 行）：
- `server/db.py`：连接（每线程一个连接或加锁的连接池）、PRAGMA、迁移、通用查询。
- `server/security.py`：密码哈希与校验、策略、会话令牌、锁定。
- `server/storage.py`：页图存取（魔数校验、按年月目录、原子写入：先写临时文件再 rename）、删除。
- `server/queue_worker.py`：识别队列与工作线程、启动恢复、取消。
- `server/retention.py`：每小时清理线程。
- `server/audit.py`：审计写入（只追加）与查询。
- `server/api.py`（或按资源拆分）：路由与处理函数；`server/app.py` 只负责启动、静态文件、路由分发。
- `server/manage.py`：契约第 5 节的命令行全部子命令。
- `server/config.py`：增加契约第 5 节新配置键，默认配置路径按平台：Linux `/etc/ocr-workbench/config.json`，其他平台为项目根 `config.json`；`--config` 可覆盖。`data_dir` 默认 Linux `/var/lib/ocr-workbench`，其他平台项目根 `data/`。

要求：
1. 契约第 2–5 节全部实现；路由不匹配返回 404 JSON；请求体大小先查 Content-Length 再读取；所有 SQL 参数化。
2. 静态文件服务保留（`web/`），`index.html` 不缓存，其他静态资源可缓存。
3. v1 的 `POST /api/ocr/page` 删除（前端将改用 v2），`/api/health` 按 v2 精简。
4. 并发安全：SQLite 写操作串行化（一个全局写锁或 `BEGIN IMMEDIATE`），工作线程与请求线程并发时不出现 `database is locked`。
5. 关停：收到 SIGTERM/SIGINT 时停止接收新请求、等待进行中的识别最多 10 秒、关闭数据库。
6. `config.example.json` 更新为 v2 键（`api_key` 留空）。

## 完成定义

1. `python -m unittest discover -s server/tests` 全部通过（Python 3.12 与 3.8 都要过；本机 3.8 运行时在 `../OCR-Windows-Portable.zip` 的 runtime 里，可解压到临时目录使用，或在回话中说明未验证）。
2. 新增测试至少覆盖：迁移幂等；密码哈希/策略/锁定与解锁；登录、登出、会话空闲过期、改密后旧会话失效、必须改密拦截；CSRF 头缺失 403；经办访问他人材料 404；管理员不能改他人文本；建材料→传图→（模拟模式）识别完成→改文本退回 pending→核对→导出登记→结束作业 全流程；版本冲突 409；魔数与类型不符 415/400；重试/取消；启动恢复 recognizing→queued；清理任务删除过期页图并记一条审计；软删除 7 天后清理；`audit_log` 无 UPDATE/DELETE（扫描源码断言）；日志中不出现识别文本与密码（捕获日志断言）；最后一个管理员保护；manage.py init/create-user/reset-password/backup/purge-now/check 的基本行为。
3. 所有含中文的文件通过 AGENTS.md 的 `???` 自检。
4. 每 3 步追加 `.dispatch/v2-backend.progress.md`，裁决写「裁决：决定；理由；错了代价」。契约有歧义时按最安全的理解实现并记裁决；确需改契约的写在回话「契约问题」一节，不要自己改 `docs/`。
5. 回话只写结论、改动文件:行号、测试结果、裁决、契约问题、遗留，不贴源码。

## 文件归属

- 可写：`server/**`、`config.example.json`、`start.cmd`、`start-mock.cmd`（如需适配新参数）。
- 禁碰：`web/**`（另一执行者在改前端）、`deploy/**`（另一执行者在写部署脚本）、`docs/**`、`AGENTS.md`、`README.md`、`.dispatch/` 下说明文件、上级目录。

## 边界

只用标准库；不访问外网；不连真实模型地址（测试一律模拟模式或本地假上游）。
