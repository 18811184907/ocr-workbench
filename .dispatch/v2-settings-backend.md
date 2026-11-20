# 任务：运行参数改由管理员界面配置（后端与部署）

工作目录 `e:\大模型\OCR\ocr-app`。先读 `AGENTS.md`、`docs/CONTRACT-v2.md` 第 7 节**修订 7**（本任务的规格，以它为准）。当前提交 `9abf295`，后端 138 项、部署 18 项全部通过。前端由另一执行者同时按修订 7 改 `web/**`。

## 目标

使用者要求：输出上限等运行参数由管理员在界面上改，保存即生效，不再改代码或配置文件、不重启。

## 必做

1. **生效配置层**（建议新建 `server/runtime_settings.py`）：按「环境变量 > settings 表 > 配置文件 > 默认」合并出当前生效值；提供带校验的读取、批量更新（整体校验、单事务写入、全部或全不）、reset、元数据列表（修订 7 的 Item 结构）。读取要便宜（可缓存，更新时失效），线程安全。
2. **所有使用点改读生效值**：`ocr_client.recognize`（api_url、model、api_key、prompt、max_tokens、timeout_seconds、upstream_retries）、`queue_worker`（`max_concurrency` 动态：启动 16 个以内的工作线程或改用可调计数，新开始的页受当前上限约束，下调不打断进行中的页；`max_region_concurrency` 同理）、`app.py` 读体上限（max_image_bytes）、`documents.py`（max_pages、批次配额）、`api.py`（min_free_disk_mb、max_file_bytes）、`retention.py`、`security.py`（会话空闲、密码策略 `password_min_length`、`password_require_mix`，建号临时密码须满足策略）、`manage.py`（init/重置密码按策略；`check` 用生效值测模型）、`admin_api.py` stats 中的 model/upstream_configured、`app.py` 日志脱敏用当前生效 api_key。
3. **接口**：`GET/PUT /admin/settings` 新格式；`POST /admin/settings/test-model`（复用 `manage.check` 的探测逻辑，抽成共用函数；同时最多 1 个；不保存；审计 `settings_test_model`）；`/auth/me` 的 `settings.limits` 增加修订 7 列出的字段。`api.py` 路由表补新路径。旧的 `PUT /admin/settings` 平铺格式 `{image_retention_days:..}` 继续兼容（视为 values）。
4. **审计**：`settings_update` detail 按修订 7；`api_key` 一律 `***`。审计详情的中文渲染由前端负责。
5. **安全**：`api_url` 只允许 http/https、无凭据段（`user:pass@`）、长度上限；密钥不进日志、审计、错误信息、GET 响应；settings 表里的密钥随备份进入备份包，在 `deploy/README.md` 写明「备份包含模型密钥，按敏感文件保管」。
6. **部署文档与示例**：`config.example.json` 注明哪些项可在界面改（JSON 不能注释，可在 `deploy/README.md` 配置表中加「界面可改」列）；`deploy/README.md` 接入模型一节改为「登录管理页 → 设置 → 模型，填写后点测试连接，保存」，配置文件方式保留为备选。`--api-key-file` 行为不变。
7. **测试**（新建 `server/tests/test_runtime_settings.py`，并按需改旧测试）：取值顺序四层；整体校验失败不部分生效；env 锁定项不可改；api_key 不回显、不进审计与日志；改 max_tokens 后下一次上游请求体里 max_tokens 为新值（用现有假上游或 mock 方式）；max_concurrency 由 2 调到 1 后同时进行的识别不超过 1；改 max_pages 后建材料按新上限 413；密码策略改为 6 位不要求字母数字后可设 `123456`，改回默认后拒绝；test-model 并发第二个 429、模拟模式 passed=true；reset 回落到配置文件值。

## 完成定义

1. `python -m unittest discover -s server/tests`（3.12）全部通过；便携 3.8：`dist/OCR-Workbench/runtime/python.exe -c "import sys;sys.path.insert(0,'.');from server.verify import main;sys.exit(main())"` 通过（若 dist 里的旧代码影响该命令，先把 `server/` 拷进去再跑，或说明）；`python deploy/test_deploy.py` 通过。
2. 含中文的文件通过 AGENTS.md 的 `???` 自检；`deploy/README.md` 用 `python "D:/01 project/00 Claude-Codex共享能力层/capabilities/personal/plain-writing/check.py" deploy/README.md --register formal` error 为 0。
3. 每 3 步追加 `.dispatch/v2-settings-backend.progress.md`；自定取舍写「裁决：决定；理由；错了代价」。
4. 回话只写结论、改动文件:行号、测试结果、裁决、契约问题、遗留；不贴源码。

## 文件归属

- 可写：`server/**`、`deploy/**`、`config.example.json`。
- 禁碰：`web/**`、`docs/**`、`AGENTS.md`、`README.md`、`.dispatch/` 下说明文件、上级目录。契约有问题写在回话「契约问题」里。

## 边界

只用标准库，兼容 Python 3.8；不联网；不连真实模型地址；不提交 git。

## 续派说明（第 2 次）

上一次只读了规格就交回，未改代码。这次必须把「必做」1–7 全部实现并跑完「完成定义」里的测试后再交回；中途不要停下来汇报。进度接着写 `.dispatch/v2-settings-backend.progress.md`。
