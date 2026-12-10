# 派发 T13：manage.py 支持 MySQL，新增 SQLite → MySQL 迁移命令

仓库 `e:\大模型\OCR\ocr-app`，分支 `feat/prototype-system`，不要切分支、不要提交。先读 `AGENTS.md`、计划 `docs/plans/2026-11-20-mysql.md`、上一轮结果 `qa/dispatch/T12-mysql-db.result.md`。

T12 已验收。Claude 在验收时改了 `server/db.py` 三处，保持不变：`insert_ignore` 在 SQLite <3.24 时退回 `OR IGNORE`、`upsert` 的 SQLite 分支用 `OR REPLACE`、MySQL 连接失败的报错保留错误码与原因（密码替换为 `***`）。

## 目标

1. **现有子命令在 MySQL 模式下的行为**（`server/manage.py`）
   - `init`、`create-user`、`reset-password`、`purge-now`：走 `Database.from_config`，两种后端都能用。
   - `check`：MySQL 模式下检查能否连接、schema 版本、表齐全、`SELECT 1`；替代 SQLite 的 `integrity_check`/`foreign_key_check`。输出里不出现密码。
   - `backup`：MySQL 模式下打包 `images/` 目录；若 PATH 上有 `mysqldump`（或配置项 `mysqldump_path` 指定），用 `--single-transaction --routines=false --set-gtid-purged=OFF` 导出到归档内 `mysql.sql`，密码通过环境变量 `MYSQL_PWD` 传给子进程，不出现在命令行参数里；找不到 mysqldump 时仍打包图片，但以非零退出码结束并提示「数据库部分未备份，请由 DBA 备份或安装 mysqldump」。保留 `--keep` 语义。
   - `restore`：MySQL 模式下只恢复图片；归档内有 `mysql.sql` 时打印「数据库请由 DBA 用 mysql 客户端导入」的说明，不自动导入（避免误覆盖生产库），退出码 0。
2. **新增子命令 `migrate-to-mysql`**
   - 参数：`--from <SQLite 数据目录>`（含 `ocr.db`）；目标库取当前配置（必须是 `db_backend=mysql`，否则报错）。
   - 前置检查：源库 schema 版本必须为 3（低于 3 时先用 SQLite 打开一次完成升级）；目标库除 `schema_version` 外各业务表必须为空，否则拒绝并列出非空表。
   - 按外键依赖顺序逐表复制：users → sessions → batches → documents → pages → favorites → audit_log → settings → model_profiles。保留原 id；MySQL 生成列 `open_user_id` 不写入；每表一个事务，批量（每批 500 行）插入。
   - 完成后逐表核对行数并打印对照；任一表不一致则以非零退出。最后把各表 AUTO_INCREMENT 调到 `MAX(id)+1`。
   - 图片：源数据目录与目标 `data_dir` 不同时，复制 `images/` 目录（已存在的同名文件跳过）；相同则不动。
   - 运行期间持有维护锁（沿用 `maintenance_lock`），服务正在运行时拒绝执行（沿用 restore 的「监听端口存在时拒绝」判断）。
3. **部署脚本**（`deploy/**`）：`install.sh`/`upgrade.sh` 不需要强制 MySQL；在 `deploy/README.md` 补一节「改用 MySQL」：建库语句（`CREATE DATABASE ocr DEFAULT CHARACTER SET utf8mb4`）、建账号授权（只授该库）、配置项写法、`migrate-to-mysql` 用法、备份说明。`deploy/validate.py` 若校验配置键，补上新键。
4. **测试**：`server/tests/test_manage.py`（或新文件 `test_manage_mysql.py`）补：MySQL 模式 check 通过、backup 在无 mysqldump 时非零退出且图片已打包、mysqldump 存在时命令行不含密码（用假的 mysqldump 脚本断言参数与环境）、迁移正常路径（SQLite 造数 → 迁移 → 行数与关键字段一致、收藏、模型配置、审计都在、id 不变、迁移后能继续插入新行不撞 id）、目标非空拒绝、配置不是 mysql 时拒绝。MySQL 相关用例在 `OCR_TEST_DB` 未设为 mysql 时跳过。

## 测试库

本机 MySQL 8.4.11 测试实例：`127.0.0.1:3307`，环境变量 `OCR_TEST_MYSQL_*` 已提供；账号对 `ocr_%` 库有全部权限。

## 完成定义

- `python -m unittest discover -s server/tests` 在 SQLite 下全部通过；`OCR_TEST_DB=mysql` 下全部通过（跳过清单更新后逐条列出）。
- `python server/manage.py --help` 列出 `migrate-to-mysql`。
- 兼容 Python 3.8。

## 产出与回话格式

- 每完成 3 步写 `qa/dispatch/T13-mysql-manage.progress.md`；自定取舍记「裁决：决定；理由；错了代价」。
- 回话只写：每条目标的处理结论与文件:行号、裁决、跳过清单、未验证项。不贴源码。

## 文件归属

- 可改：`server/manage.py`、`server/config.py`（只加 `mysqldump_path`）、`config.example.json`（同上）、`server/tests/test_manage*.py`、`server/tests/dbfixture.py`（如需）、`deploy/**`、`qa/dispatch/T13-mysql-manage.progress.md`。
- 禁碰：`server/db.py`（发现问题写进回话，由 Claude 改）、`server/_vendor/**`、其他 `server/*.py`、`web/**`、`docs/**`、`AGENTS.md`、`README.md`、`dist/**`、`config.json`。

## 边界

- 不连任何非本机数据库；不调用任何真实模型地址；不做 git 提交。
