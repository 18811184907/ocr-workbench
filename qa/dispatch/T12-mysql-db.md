# 派发 T12：数据层支持 MySQL（与 SQLite 可切换）

仓库 `e:\大模型\OCR\ocr-app`，分支 `feat/prototype-system`，不要切分支、不要提交。先读 `AGENTS.md` 和计划 `docs/plans/2026-11-20-mysql.md`（范围决定、设计、完成定义以它为准，本说明只补执行细节）。

## 目标

1. **配置**（`server/config.py`、`config.example.json`）
   - 新增 `db_backend`：`sqlite`（默认）或 `mysql`。
   - 新增 MySQL 连接项：`mysql_host`（默认 127.0.0.1）、`mysql_port`（3306）、`mysql_user`、`mysql_password`、`mysql_database`、`mysql_ssl`（默认 true）、`mysql_ssl_ca`（默认空，填了就校验证书）。沿用现有 `OCR_<KEY>` 环境变量覆盖机制，`OCR_MYSQL_PASSWORD` 自然可用。
   - `db_backend=mysql` 时校验 user/database 非空。密码不得出现在任何日志、异常文本、`/api/health`、设置接口返回中。
2. **驱动**：PyMySQL 1.1.2 已由 Claude 放在 `server/_vendor/pymysql/`（勿改其源码）。在 `server/db.py` 里按需把 `server/_vendor` 加入 `sys.path` 后再 `import pymysql`；只在 mysql 模式下导入，sqlite 模式不得依赖它。
3. **`server/db.py` 方言化**：按计划「设计」第 1 条实现。要点：
   - 对外接口不变；新增 `Database.from_config(config)`；`Database(data_dir)` 仍为 SQLite。
   - 业务 SQL 统一写 `?`；MySQL 执行前转 `%s`，只替换引号字面量之外的 `?`，并把字面量里的 `%` 转义成 `%%`。
   - 新增 `insert_ignore`、`upsert` 帮助方法；导出与后端无关的 `IntegrityError`、`OperationalError`，以及 `is_busy(exc)`（SQLite 的 locked/busy，MySQL 的 1205 锁等待超时、1213 死锁）。
   - MySQL：`autocommit=True` 下用 `START TRANSACTION`/SAVEPOINT；会话级 `READ COMMITTED`、`time_zone` 不设（时间是字符串）；`charset='utf8mb4'`；事务外执行前若连接已断则 `ping(reconnect=True)` 重试一次；游标用 DictCursor 让 `query/one` 返回 dict；`execute` 返回的对象需支持 `lastrowid`、`rowcount`、`fetchone`、`fetchall`（与现在 sqlite3 Cursor 用法一致）。
   - MySQL DDL 单独一份，一次建到 schema 版本 3，`schema_version` 表两端共用；`settings.key` 列用反引号；需建索引或唯一约束的文本列用 `VARCHAR`（长度自定，记裁决），大文本用 `MEDIUMTEXT`；引擎 InnoDB、`utf8mb4`；外键保留；「每人一个 open 作业」用生成列 + 唯一索引；CHECK 约束保留。
4. **调用点改造**：`api.py`、`documents.py`、`model_profiles.py`、`queue_worker.py`、`retention.py`、`runtime_settings.py`、`security.py` 等文件里的 `INSERT OR IGNORE/REPLACE`、`sqlite3.*Error`、`self.db.conn` 直接访问全部换成第 3 条的接口。所有 SQL 里出现 `settings` 表的 `key` 列处加反引号（SQLite 也认反引号）。
5. **设置变更检测**（`runtime_settings.py:86`）：改为 `settings` 表里的 `_rev` 计数，写设置（含 model_profiles 切换当前模型那处）时在同一事务里加一，读取时比较；不再用 `total_changes`、`PRAGMA data_version`。保留现有「维护进程另行写入也能被察觉」的语义，原有测试要继续通过。
6. **启动入口**：`server/app.py`、`server/api.py` 等创建 `Database` 处改用 `from_config`；`/api/health` 增加 `"db": "sqlite"|"mysql"`。
7. **前端一处**：`web/management.js` 设置页「运行状态」显示「数据库：SQLite / MySQL」（取自 health）；`web/index.html` 中 `?v=20261119i` 全部改为 `?v=20261120a`。
8. **测试切换后端**：在 `server/tests/` 加一个公共夹具（如 `server/tests/dbfixture.py`）：环境变量 `OCR_TEST_DB=mysql` 时，每个测试用例新建一个随机库名 `ocr_t_<hex>`、结束后删除，连接参数取 `OCR_TEST_MYSQL_HOST/PORT/USER/PASSWORD`；未设时仍走临时目录 SQLite。现有直接 `Database(tmpdir)` 或经 config 创建库的测试改为走这个夹具，使整套测试能在两种后端各跑一遍。仅与 SQLite 文件本身相关、MySQL 下无意义的用例（例如 manage.py 的 SQLite 备份）可以按后端条件跳过，但要在回话里逐条列出。
9. **新增用例**（计划「完成定义」第 2 条中属于本任务的部分）：占位符转换、两方言 upsert/insert_ignore 一致、IntegrityError 映射、生成列约束、断线重连、`_rev` 检测、health 不含密码。

`server/manage.py` 本轮只做到「能 import、sqlite 模式行为不变」：如它直接用了被改掉的接口（`sqlite3.connect` 备份恢复部分不动），做最小适配。它的 MySQL 功能是下一轮 T13。

## 测试库

本机 MySQL 8.4.11 测试实例由 Claude 启动：`127.0.0.1:3307`，账号见环境变量（Claude 运行时会提供 `OCR_TEST_MYSQL_*`）。账号有建库删库权限。沙箱内连不上就只跑 SQLite，回话说明，由 Claude 在沙箱外跑 MySQL 那遍。

## 完成定义

- `python -m unittest discover -s server/tests` 在 SQLite 下全部通过。
- 能连测试库时：`OCR_TEST_DB=mysql` 下同一命令全部通过（条件跳过的用例逐条列出）。
- `node web/tests/verify.cjs` 通过。
- `grep -rn "sqlite3" server --include=*.py` 只剩 `server/db.py`、`server/manage.py` 与测试文件。
- 兼容 Python 3.8：不用 3.9+ 语法（如 `dict | dict`、`str.removeprefix`、内置泛型 `list[int]` 注解）。

## 产出与回话格式

- 每完成 3 步写 `qa/dispatch/T12-mysql-db.progress.md`；自定取舍记「裁决：决定；理由；错了代价」。
- 回话只写：每条目标的处理结论与文件:行号、裁决、条件跳过清单、未验证项。不贴源码。

## 文件归属

- 可改：`server/**`（`server/_vendor/**` 只读）、`config.example.json`、`web/management.js`（只加运行状态一行）、`web/index.html`（只改版本号）、`web/tests/**`（如运行状态有断言需同步）、`qa/dispatch/T12-mysql-db.progress.md`。
- 禁碰：`server/_vendor/**`、`docs/**`、`AGENTS.md`、`README.md`、`design/**`、`dist/**`、`deploy/**`、`config.json`、其他 `web/**`。

## 边界

- 不连任何非本机数据库；不调用任何真实模型地址；不做 git 提交；接口除 health 加 `db` 字段外不变。
