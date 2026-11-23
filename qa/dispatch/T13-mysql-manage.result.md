1. 现有命令已支持 MySQL：账号与清理命令使用配置后端；`check` 只读校验连接、版本和表；备份通过 `MYSQL_PWD` 传密码，导出不可用时仍保留图片归档并非零退出；恢复仅处理图片。[manage.py:192](E:/大模型/OCR/ocr-app/server/manage.py:192)、[manage.py:385](E:/大模型/OCR/ocr-app/server/manage.py:385)、[manage.py:493](E:/大模型/OCR/ocr-app/server/manage.py:493)。

2. `migrate-to-mysql` 已实现：维护锁、停服检查、空库检查、500 行分批、每表事务、保留 id、行数核对、自增调整及图片复制。[manage.py:420](E:/大模型/OCR/ocr-app/server/manage.py:420)。

3. 已补 MySQL 部署说明与 `mysqldump_path`；安装升级不强制 MySQL，`validate.py` 不校验配置键，无需修改。[deploy/README.md:137](E:/大模型/OCR/ocr-app/deploy/README.md:137)、[config.py:25](E:/大模型/OCR/ocr-app/server/config.py:25)、[config.example.json:42](E:/大模型/OCR/ocr-app/config.example.json:42)。

4. 最终全量：SQLite **207 项，跳过 12 项，通过**；MySQL **207 项，跳过 11 项，通过**。新增 12 项在 Python 3.8.10 下通过，恢复权限回归另行通过；前端 60 项通过，帮助已列出新命令。[test_manage_mysql.py:21](E:/大模型/OCR/ocr-app/server/tests/test_manage_mysql.py:21)、[进度记录:81](E:/大模型/OCR/ocr-app/qa/dispatch/T13-mysql-manage.progress.md:81)。未切分支、未提交，未修改 `server/db.py`。

裁决：

- 每表事务失败后保留此前完成的表；重试须先清空目标或换空库。
- `check` 使用只读预检，避免自动建表掩盖问题。
- 导出增加 `--no-tablespaces`，避免要求实例级表空间权限。
- 迁移会话启用 `NO_AUTO_VALUE_ON_ZERO`，保留显式零 id。
- 恢复仅替换图片，并保留原图片目录。

MySQL 跳过清单，均为 SQLite 专属：

1. `test_legacy_sqlite_without_on_conflict`
2. `test_backup_keeps_snapshot_images_when_original_is_deleted`
3. `test_backup_purge_check_and_restore`
4. `test_backup_retention_and_invalid_keep`
5. `test_restore_rejects_future_schema_without_moving_current_data`
6. `test_restore_rejects_listening_port_without_pid_file`
7. `test_restore_rejects_unsafe_archive_and_running_service`
8. `test_v2_migration_transaction_rollback`
9. `test_v2_upgrade_preserves_data_and_restart`
10. `test_failed_migration_rolls_back`
11. `test_old_schema_upgrade_and_restart`

SQLite 跳过清单，均为 MySQL 专属：

1. `test_disconnect_reconnect_and_transaction_does_not_retry`
2. `test_backup_without_dump_retains_images_and_keep`
3. `test_check_and_missing_table`
4. `test_check_connection_failure_hides_password`
5. `test_check_does_not_recreate_schema_and_rejects_wrong_version`
6. `test_dump_password_environment_and_restore_images_only`
7. `test_failed_dump_still_archives_images_without_partial_sql`
8. `test_migration_in_place_upgrades_v2_and_keeps_images`
9. `test_migration_preserves_all_rows_ids_and_next_insert`
10. `test_migration_rejects_future_source_and_maintenance_lock`
11. `test_nonempty_target_and_running_service_rejected`
12. `test_restore_images_only_archive_and_rejects_unsafe_paths`

未验证或未通过项：

- `portable-tools/checks.py verify` 未通过：缺少 `.codex/portable-checks.json`，该文件不在允许修改范围。
- 真实 `mysqldump`、自定义 CA、Linux 实际部署及属主恢复、浏览器流程、Python 3.8.10 全量未验证。
- 本轮为作者自审，无独立审查。