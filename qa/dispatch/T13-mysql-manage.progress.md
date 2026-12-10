# T13 执行进度

## 第 1—3 步

1. 已读 AGENTS、计划、T12 结果及现有管理命令、数据库接口、测试夹具。当前分支符合要求；原有未提交改动保留，db.py 不修改。
2. 复用内部 Database、maintenance_lock、require_stopped、归档安全校验和随机本机测试库；导出使用用户指定的 mysqldump，不引入新依赖。
3. 新增 6 项测试，先执行 MySQL 测试：2 个失败、4 个错误，原因分别为未检查数据库、未打包图片、新命令和导出调用尚未实现。命令：OCR_TEST_DB=mysql python -m unittest discover -s server/tests -p test_manage_mysql.py。

裁决：按每表一个事务实施，不自动回滚已完成的表；理由：符合派发的事务边界，避免大事务；错了代价：失败后须由管理员清空目标库或改用新空库后重试。

## 第 4—6 步

4. 完成 MySQL 备份、图片恢复、只读数据库检查与迁移命令。迁移使用 500 行多值插入，核对九表行数，重置六张含 id 表的自增值；源、目标图片目录均持维护锁。
5. 新增 mysqldump_path 默认值和示例配置，部署手册补充建库授权、配置、迁移和备份恢复。validate.py 仅校验包摘要，不校验配置键，无需改动；安装、升级保持原后端选择。
6. 首轮实现后 6 项新增测试全部通过（16.778 秒）。假导出脚本已在真实子进程检查参数与 MYSQL_PWD；迁移包含 501 条审计，覆盖跨批次、九表字段比对、六表继续插入、收藏与模型配置。

裁决：MySQL check 先用原始只读连接校验；理由：Database 构造会自动建表，不能让检查修复或掩盖缺表；错了代价：检查多建一次短连接。

裁决：MySQL 恢复只替换 images/，不替换整个 data_dir；理由：保留运行标记、其他数据与本地归档，数据库导入交 DBA；错了代价：管理员需另行协调数据库与图片的恢复时点。

## 第 7—9 步

7. SQLite 全量首跑：201 项，跳过 6 项，通过，耗时 298.204 秒。其后新增边界用例，最终结果待下轮记录。
8. 追加缺 schema 不重建、错误版本拒绝、未安装导出程序、仅图片归档恢复与路径安全、同目录迁移并升级版本 2、源未来版本和维护锁拒绝。MySQL 全量验证进行中。
9. --help 已列出新命令，git diff --check 通过。部署手册 formal 检查 error=0；进度文稿一处用词 error 已改。portable-tools/checks.py verify 因缺少 .codex/portable-checks.json 未通过；该文件不在可改范围，不自行创建。

裁决：导出增加 --no-tablespaces；理由：应用只需单库权限，避免导出表空间要求实例级 PROCESS 权限；错了代价：表空间管理信息不纳入导出，交 DBA 管理。

## 第 10—12 步

10. MySQL 首轮全量：206 项，跳过 11 项，通过，耗时 487.638 秒。最终追加连接失败保密用例，并增强 id=0 保留和 purge-now 入口验证，最终两端全量顺序运行中。
11. 便携包 Python 3.8.10 执行本轮新增 12 项用例全部通过，耗时 48.316 秒，包括九表迁移、501 条审计、id=0、旧库升级、导出子进程、恢复和拒绝路径。只读运行便携解释器，未改 dist 文件。
12. 前端 node web/tests/verify.cjs：60 项全部通过，退出码 0。三个改动 Python 文件通过 3.8 语法解析，六个改动文件通过 UTF-8 与问号占位损坏检查。文稿 formal 检查 error=0；手册 warning 属操作指令、覆盖文件等技术含义，保留。

裁决：迁移会话启用 NO_AUTO_VALUE_ON_ZERO；理由：SQLite 显式 id=0 也应原样保留；错了代价：仅本次迁移连接的零值插入行为变化，不改实例配置。

## 跳过清单

MySQL 模式 11 项（SQLite 文件、旧运行时及原生升级行为）：

1. test_db_dialects.DialectTest.test_legacy_sqlite_without_on_conflict
2. test_manage.ManageTest.test_backup_keeps_snapshot_images_when_original_is_deleted
3. test_manage.ManageTest.test_backup_purge_check_and_restore
4. test_manage.ManageTest.test_backup_retention_and_invalid_keep
5. test_manage.ManageTest.test_restore_rejects_future_schema_without_moving_current_data
6. test_manage.ManageTest.test_restore_rejects_listening_port_without_pid_file
7. test_manage.ManageTest.test_restore_rejects_unsafe_archive_and_running_service
8. test_models.MigrationTest.test_v2_migration_transaction_rollback
9. test_models.MigrationTest.test_v2_upgrade_preserves_data_and_restart
10. test_revision8.Migration8Test.test_failed_migration_rolls_back
11. test_revision8.Migration8Test.test_old_schema_upgrade_and_restart

SQLite 模式 12 项（MySQL 专用，设置 OCR_TEST_DB=mysql 后执行）：

1. test_db_dialects.DialectTest.test_disconnect_reconnect_and_transaction_does_not_retry
2. test_manage_mysql.MysqlManageTest.test_backup_without_dump_retains_images_and_keep
3. test_manage_mysql.MysqlManageTest.test_check_and_missing_table
4. test_manage_mysql.MysqlManageTest.test_check_connection_failure_hides_password
5. test_manage_mysql.MysqlManageTest.test_check_does_not_recreate_schema_and_rejects_wrong_version
6. test_manage_mysql.MysqlManageTest.test_dump_password_environment_and_restore_images_only
7. test_manage_mysql.MysqlManageTest.test_failed_dump_still_archives_images_without_partial_sql
8. test_manage_mysql.MysqlManageTest.test_migration_in_place_upgrades_v2_and_keeps_images
9. test_manage_mysql.MysqlManageTest.test_migration_preserves_all_rows_ids_and_next_insert
10. test_manage_mysql.MysqlManageTest.test_migration_rejects_future_source_and_maintenance_lock
11. test_manage_mysql.MysqlManageTest.test_nonempty_target_and_running_service_rejected
12. test_manage_mysql.MysqlManageTest.test_restore_images_only_archive_and_rejects_unsafe_paths

## 未验证或未通过

- portable-tools/checks.py verify 退出 1：缺少项目 .codex/portable-checks.json，文件归属不允许新增。
- 真实 mysqldump 可执行程序导出、自定义 CA 连接、Linux root 所有权恢复与实际部署未验证。导出参数、环境和归档已由假脚本真实子进程验证。
- 浏览器流程不在本轮改动范围，未执行；Python 3.8.10 仅运行新增 12 项，未跑全量。
- 作者自审，无独立审查。未切分支、未提交；未改 db.py、vendor、web、docs、config.json 或其他派发范围外文件。

## 第 13—15 步

13. 自审发现 root 向新数据目录恢复时，图片虽分配给服务账号，父数据目录仍属 root。先写行为测试并实际观察失败：缺少父目录 chown 调用。
14. 新建目录时补 0750 权限与服务账号所有权；同一测试通过，随后合并进图片恢复场景并通过该回归。真实 Linux 权限仍待部署验收。
15. 最终 SQLite 全量：207 项、跳过 12 项，通过，耗时 281.077 秒，退出码 0。已按顺序进入最终 MySQL 全量；其将包含最终连接失败、零 id、清理入口和父目录所有权检查。

## 第 16—18 步：最终交接

16. 最终 MySQL 全量：207 项、跳过 11 项，通过，退出码 0。命令为 OCR_TEST_DB=mysql python -m unittest discover -s server/tests；运行跨环境日期更新，工具报告总耗时 224190.385 秒，不作为性能数据。SQLite 与 MySQL 的最终跳过清单与本文件逐条记录一致，无新增跳过。
17. 便携 Python 3.8.10 对新增 12 项通过后，补跑含新目录所有权的图片恢复场景，1 项通过（2.613 秒）；同一解释器执行 server/manage.py --help，已列出 migrate-to-mysql。
18. 最终文件范围为 server/manage.py、server/config.py（仅新增 mysqldump_path）、config.example.json（同上）、server/tests/test_manage_mysql.py、deploy/README.md 及本进度文件。git diff --check 通过，分支仍为 feat/prototype-system，未提交。构建与独立类型检查无项目配置，使用 3.8 语法解析、实际运行及前端完整检查验证；portable-tools 配置缺项仍明确记为未通过。文稿检查与 UTF-8 自检在最终写入后复核。
