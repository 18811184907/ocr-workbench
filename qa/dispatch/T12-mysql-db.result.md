1. 配置完成，包含默认值、环境变量覆盖及 MySQL 必填校验：[config.py:23](E:/大模型/OCR/ocr-app/server/config.py:23)、[config.example.json:34](E:/大模型/OCR/ocr-app/config.example.json:34)。
2. 驱动仅在 MySQL 模式加载，未修改 vendor 源码：[db.py:76](E:/大模型/OCR/ocr-app/server/db.py:76)。
3. 方言、占位符、事务、异常映射、重连、帮助方法及版本 3 DDL 已实现：[db.py:23](E:/大模型/OCR/ocr-app/server/db.py:23)。
4. 业务调用点已适配，`sqlite3` 引用范围符合要求：[api.py:208](E:/大模型/OCR/ocr-app/server/api.py:208)、[security.py:100](E:/大模型/OCR/ocr-app/server/security.py:100)、[queue_worker.py:149](E:/大模型/OCR/ocr-app/server/queue_worker.py:149)。
5. 设置检测改用 `_rev`，设置写入和模型切换均在事务内递增：[runtime_settings.py:84](E:/大模型/OCR/ocr-app/server/runtime_settings.py:84)、[model_profiles.py:188](E:/大模型/OCR/ocr-app/server/model_profiles.py:188)。
6. 启动入口使用 `from_config`，health 返回 `db`；manage 仅作入口适配：[api.py:50](E:/大模型/OCR/ocr-app/server/api.py:50)、[manage.py:356](E:/大模型/OCR/ocr-app/server/manage.py:356)。
7. 运行状态增加数据库类型，资源版本更新；前端完整检查 **60 个用例通过**：[management.js:193](E:/大模型/OCR/ocr-app/web/management.js:193)、[index.html:7](E:/大模型/OCR/ocr-app/web/index.html:7)。
8. 公共夹具支持随机建库、清理和重开连接。最终全量：**SQLite 194 个用例通过，跳过 1 个；MySQL 194 个用例通过，跳过 10 个**：[dbfixture.py:14](E:/大模型/OCR/ocr-app/server/tests/dbfixture.py:14)。
9. 新增用例及密码保密检查完成，并补充请求日志过滤；Python 3.8 语法检查通过，便携 3.8.10 下新增数据层测试通过：[test_db_dialects.py:13](E:/大模型/OCR/ocr-app/server/tests/test_db_dialects.py:13)、[app.py:311](E:/大模型/OCR/ocr-app/server/app.py:311)。

裁决：

- 索引名称列用 `VARCHAR(255)`，token 用 64，状态和协议用 16，时间用 40，大文本用 `MEDIUMTEXT`。
- MySQL 忽略重复采用重复键无操作更新，保留外键和 CHECK 错误。
- LIKE 查询使用 `!` 转义，避免两端反斜杠规则差异。
- MySQL 的 `disk.db_bytes` 返回 0，不表示服务端实际占用：[db.py:366](E:/大模型/OCR/ocr-app/server/db.py:366)。

MySQL 条件跳过的 10 项均涉及 SQLite 文件：

1. 备份、清理、检查及恢复：[test_manage.py:89](E:/大模型/OCR/ocr-app/server/tests/test_manage.py:89)。
2. 拒绝不安全归档及运行中恢复：[test_manage.py:116](E:/大模型/OCR/ocr-app/server/tests/test_manage.py:116)。
3. 备份留存及无效参数：[test_manage.py:142](E:/大模型/OCR/ocr-app/server/tests/test_manage.py:142)。
4. 监听端口存在时拒绝恢复：[test_manage.py:152](E:/大模型/OCR/ocr-app/server/tests/test_manage.py:152)。
5. 备份保留快照图片：[test_manage.py:199](E:/大模型/OCR/ocr-app/server/tests/test_manage.py:199)。
6. 恢复拒绝未来版本：[test_manage.py:238](E:/大模型/OCR/ocr-app/server/tests/test_manage.py:238)。
7. 版本 2 升级保留数据及重启：[test_models.py:205](E:/大模型/OCR/ocr-app/server/tests/test_models.py:205)。
8. 版本 2 升级失败回滚：[test_models.py:235](E:/大模型/OCR/ocr-app/server/tests/test_models.py:235)。
9. 版本 1 升级及重启：[test_revision8.py:20](E:/大模型/OCR/ocr-app/server/tests/test_revision8.py:20)。
10. 版本 1 升级失败回滚：[test_revision8.py:48](E:/大模型/OCR/ocr-app/server/tests/test_revision8.py:48)。

SQLite 仅跳过 MySQL 专用断线测试：[test_db_dialects.py:135](E:/大模型/OCR/ocr-app/server/tests/test_db_dialects.py:135)。

未验证或未通过项：

- Edge、Chrome 均在 CDP `Page.enable` 超时，浏览器流程需 Claude 外部复跑；MySQL 浏览器流程未执行。
- 自定义 CA 实连接、Python 3.8.10 全量测试未验证。
- `portable-tools/checks.py verify` 因缺少项目配置未通过；`.codex` 不在本轮可改范围。
- 分支未切换、未提交。完整记录见 [T12 进度](E:/大模型/OCR/ocr-app/qa/dispatch/T12-mysql-db.progress.md)。