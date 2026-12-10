# T12 MySQL 数据层进度

## 第 1 批：核对、失败测试、数据层实现

- 已读计划、项目约定及共享规则；当前分支为 feat/prototype-system，不切分支、不提交。
- 已保留原有前端及截图改动。检索现有数据库模块及随包 PyMySQL；使用已指定的驱动，不新增外部依赖。
- 新增配置、占位符及帮助方法测试，首次运行因缺少目标接口失败。随后加入方言、MySQL DDL、连接与事务适配，改造业务调用。
- 首轮帮助方法断言通过，但测试清理顺序导致 Windows 文件占用；正在修正夹具生命周期。
- 裁决：索引名称类列取 VARCHAR(255)，token_hash 取 VARCHAR(64)，状态与协议取 VARCHAR(16)，时间取 VARCHAR(40)，其他大文本用 MEDIUMTEXT；理由：满足当前接口长度限制并控制索引长度；错了代价：超长旧数据迁移需预先检查。
- 裁决：insert_ignore 在 MySQL 使用重复键无操作更新；理由：INSERT IGNORE 会吞掉外键及无效数据错误；错了代价：重复时 rowcount 由后端原生语义决定，业务不依赖此值。
- portable-checks.json 当前不存在，且派发文件归属不允许新增 .codex 文件；直接执行全部指定检查，同时报告统一验证器的实际结果。

## 第 2 批：调用点、测试夹具、前端

- 收藏、模型、设置写入及异常处理已使用统一接口；启动与管理入口用 from_config，health 增加 db。
- 公共夹具已实测连接本机 MySQL，随机建库、删库；配置中的连接参数不输出。新增跨连接设置检测、回滚、open 作业唯一约束、外键与 CHECK、断线恢复及密码隐藏用例。
- MySQL 新增 8 个用例通过。CHECK 错误码 3819 原先被驱动归为操作异常，失败测试复现后已映射为统一完整性异常。
- 前端运行状态增加数据库一行，资源版本更新为 20261120a。补充简化 DOM 和数据库显示测试后，node web/tests/verify.cjs 通过（60 个用例）。
- 第一轮 SQLite 全量测试 186 个用例，仅 health 字段集合旧断言失败；已同步 db 字段，待最终全量重跑。
- 裁决：历史查询用 ! 转义 LIKE 通配符，并对输入中的 ! 加倍；理由：避免两端反斜杠字面量规则不同；错了代价：需通过原有含通配符查询用例确认行为。
- 裁决：本轮仅对 SQLite 文件迁移和备份恢复用例条件跳过；版本过新拒绝、管理账号及模型探测继续跑 MySQL；理由：T13 尚未实现 MySQL 备份恢复；错了代价：相关 MySQL 管理能力留待 T13 验收。

## 第 3 批：边界验证、完整性检查、遗漏修复

- 已验证两个受控错误替身：简单替换所有问号、停止增加设置版本；对应测试均失败，恢复原函数后通过。
- 新增仅含键列的 upsert 边界测试，先得到 SQL 不完整错误，再补充无更新列时忽略重复的实现。
- 新增游标结果、TLS 开关和连接错误隐藏密码测试。SQLite 下新增 10 个用例通过，其中 MySQL 断线用例条件跳过；MySQL 下 10 个用例全部通过。
- 发现 admin_api 直接读取本地 ocr.db 文件；新增失败用例复现后改用 db.size_bytes，MySQL 下正常返回。
- 裁决：MySQL 的 disk.db_bytes 返回 0；理由：现有字段表示应用目录中的数据库文件大小，MySQL 文件由独立服务管理；错了代价：该字段不能表示 MySQL 服务端实际占用，需后续单独扩充监控。
- Python 3.8 AST 语法与 UTF-8 检查通过（38 个自有 Python 文件）；git diff --check 通过。
- portable-tools/checks.py verify 已实际执行，因缺少 .codex/portable-checks.json 返回失败提示，未视为通过；按派发边界未新增该文件。
- 当前由作者自审，未委派独立审查。

## 第 4 批：运行时验证与浏览器检查

- 第一轮 MySQL 全量：191 个用例，10 个条件跳过；三个运行状态相关失败均来自本地 ocr.db 大小读取，已由 size_bytes 修复。待最终全量重跑。
- 便携运行时 dist/ 下 Python 3.8.10 只读执行新增用例：SQLite 10 个用例通过（跳过 MySQL 专用断线用例 1 个），MySQL 10 个全部通过；未修改便携包文件。
- 浏览器检查执行原有 `web/tests/e2e-prototype.cjs` 的 main；仅把截图写入重定向到临时目录，保留原有截图。测试服务和浏览器已启动，但 CDP Page.enable 超时退出，未进入页面流程；需 Claude 在隔离环境外复跑。
- 文稿检查用于本进度与新增界面文案；源代码已有提示与历史注释未作表达调整，以保留接口行为。

## 第 5 批：SQLite 全量与日志保密补测

- SQLite 全量通过：193 个用例，跳过 MySQL 专用断线恢复 1 个，耗时 213.470 秒。
- 补查请求日志发现原有过滤仅处理模型密钥。新增数据库密码日志测试，实际失败后在 app.py 中补充数据库密码过滤，并在截断路径之前过滤；同一测试已通过。
- 日志过滤同时处理记录的用户名；配置及内部连接选项未输出。
- 已启动包含日志补测的最终 MySQL 全量验证；随后复核 SQLite 最终状态。

## 第 6 批：MySQL 最终全量结果

- 最终 MySQL 全量通过：`OCR_TEST_DB=mysql python -m unittest discover -s server/tests`，194 个用例、10 个条件跳过，耗时 296.255 秒，退出码 0。
- 本机另有 Chrome，已开始第二次浏览器流程检查，仍把截图写入临时目录；待结果。
- SQLite 最终代码新增了日志过滤及一个测试，将再跑全量。

MySQL 条件跳过清单（均为 SQLite 文件迁移或归档恢复语义）：

1. `test_manage.ManageTest.test_backup_purge_check_and_restore`
2. `test_manage.ManageTest.test_restore_rejects_unsafe_archive_and_running_service`
3. `test_manage.ManageTest.test_backup_retention_and_invalid_keep`
4. `test_manage.ManageTest.test_restore_rejects_listening_port_without_pid_file`
5. `test_manage.ManageTest.test_backup_keeps_snapshot_images_when_original_is_deleted`
6. `test_manage.ManageTest.test_restore_rejects_future_schema_without_moving_current_data`
7. `test_models.MigrationTest.test_v2_upgrade_preserves_data_and_restart`
8. `test_models.MigrationTest.test_v2_migration_transaction_rollback`
9. `test_revision8.Migration8Test.test_old_schema_upgrade_and_restart`
10. `test_revision8.Migration8Test.test_failed_migration_rolls_back`

SQLite 仅跳过：`test_db_dialects.DialectTest.test_disconnect_reconnect_and_transaction_does_not_retry`（MySQL 连接专用）。

## 最终交接

- 最终 SQLite 全量：`python -m unittest discover -s server/tests`，194 个用例、1 个条件跳过，耗时 210.713 秒，退出码 0。
- 最终 MySQL 全量：同一命令配合 `OCR_TEST_DB=mysql`，194 个用例、10 个条件跳过，耗时 296.255 秒，退出码 0。
- 前端完整检查：`node web/tests/verify.cjs`，60 个用例通过，退出码 0；包括数据库状态读取成功与失败显示。
- 兼容性：38 个自有 Python 文件通过 Python 3.8 语法解析及 UTF-8 检查；便携 Python 3.8.10 新增数据层用例 SQLite 9 个通过、1 个专用用例跳过，MySQL 10 个通过。系统 Python 为 3.12.7，全量测试使用该运行时。
- 构建与类型：项目无前端构建步骤、无独立类型检查配置；已执行前端语法与资源检查、后端语法解析和实际运行验证。
- 安全与差异：已测试密码隐藏、事务回滚、完整性约束和本机测试库限制；sqlite3 引用仅余 db.py、manage.py 与测试文件；git diff --check 通过。分支保持 feat/prototype-system，未提交。
- 文稿检查：本进度及新增界面文案 error 为 0；已有界面校验提示采用直接指令，保留检查器的语域 warning。
- 未验证：Edge、Chrome 两次浏览器流程均在 CDP Page.enable 超时，未进入页面验证，需 Claude 在隔离环境外复跑；MySQL 浏览器流程未执行。自定义 CA 的真实证书连接未验证。Python 3.8.10 未跑全量，仅跑新增数据层用例。
- 未通过的工具检查：portable-tools/checks.py verify 因项目缺少 .codex/portable-checks.json 退出失败；该目录不在派发可改范围，未新增文件。未用局部测试替代本任务要求的两端全量测试。
- T13 的 MySQL 备份、恢复和数据迁移未实施，manage.py 只改了数据库创建入口。
