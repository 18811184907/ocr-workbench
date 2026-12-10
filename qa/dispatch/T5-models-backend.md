# 派发 T5：后端实现模型配置（契约修订 9）

仓库 `e:\大模型\OCR\ocr-app`，分支 `feat/prototype-system`，不要切分支、不要提交。先读 `AGENTS.md`、`docs/CONTRACT-v2.md` 第 7 节修订 7、修订 8、**修订 9**（本任务的全部依据）、`docs/plans/2026-11-18-prototype-system.md` 末尾「追加：模型配置」。前端由另一个执行者同时按修订 9 开发，你不要改 `web/**`。

## 目标

实现修订 9 的全部后端条目：

1. `schema_version` 2→3 迁移（事务内；v2 库能升级，v3 库重复启动不报错；高于 3 仍报错），`model_profiles` 表与 `pages.model_label` 列；`manage.py restore` 接受 v1–v3。
2. 新模块（建议 `server/model_profiles.py`）：校验、CRUD、endpoint 解析、`external` 判定、ModelProfile 序列化、`active_model_id` 读写。id=0 映射到运行参数（经 `RuntimeSettings` 修改，沿用环境变量锁定与审计规则）。
3. 让 `RuntimeSettings.snapshot()`（或等效的单一入口）叠加当前使用模型的字段（protocol、endpoint、api_key、model、prompt、max_tokens、temperature、extra_headers、extra_body、model_label），队列、`test-model`、`manage.py check` 都经这一处取值，不要多处各拼一遍。
4. `ocr_client.recognize` 支持 `openai` 与 `anthropic` 两种协议、`extra_headers`、`extra_body`（null 删除键）、`temperature` 为 null 不发、openai content 为数组时拼接；错误分类沿用现有 ServiceError 规则。模拟模式行为不变。
5. 路由：`GET/POST /admin/models`、`PUT/DELETE /admin/models/{id}`、`PUT /admin/models/active`、`POST /admin/models/test`；加进 `api.py` ROUTES。注意 `admin/models/active` 与 `admin/models/\d+` 的匹配顺序。
6. 测试连接：服务端内置约 200×60、含文字「OCR 2026」的 PNG（用标准库 zlib 生成，可硬编码点阵字形或常量 base64），`max_tokens=64`、超时 ≤15 秒、不重试、模拟模式也真实调用；返回 `upstream_message`（去密钥、≤300 字）、`http_status`、`sample_text`；并发 1，否则 429 `BUSY`。
7. 识别写 `pages.model_label`；PageDTO、`/auth/me` 的 `settings.model_label`、`/admin/stats` 的 `model` 新字段。
8. `config.example.json` 若有说明字段，补一句模型可在界面「设置 → 模型配置」登记。

## 完成定义

- `python -m unittest discover -s server/tests` 全部通过。
- 新增 `server/tests/test_models.py`，每条至少一正一反，含：
  - v2→v3 迁移（用 v2 结构建库后启动），原数据保留。
  - endpoint 解析各分支；`external` 判定（127.0.0.1、10.x、192.168.x、localhost、`ocr`、`a.internal` 为内网；`api.openai.com`、8.8.8.8 为外部）。
  - 用本机 `http.server` 桩分别模拟 openai 与 anthropic：核对实际收到的路径、请求头（Bearer / x-api-key / anthropic-version / 附加头）、请求体（temperature 为 null 不出现、extra_body 合并与 null 删除、图片格式）、响应解析与 finish 映射、usage 映射。
  - 非模拟模式下切换当前模型后，下一页识别打到新桩，`model_label` 正确。
  - 测试连接：上游 401 时 `upstream_message` 带回上游 `error.message` 且不含密钥；模拟模式下也真实请求桩；`id`+`values` 覆盖且空密钥沿用已存值。
  - 校验各字段边界、重名 409、删除当前使用 409、删除 id=0 400、改 id=0 被环境变量锁定字段 400、操作员访问 403。
  - 任何接口响应、审计 detail、日志中都不出现密钥与附加头的值（断言）。
- 兼容 Python 3.8，只用标准库。

## 产出与回话

- 每 3 步写 `qa/dispatch/T5-models-backend.progress.md`；自定的取舍记「裁决：决定；理由；错了代价」。
- 回话只写：结论（测试数）、改动文件:行号范围、裁决、发现的契约问题。不贴源码。

## 文件归属

- 可改：`server/**`、`config.example.json`、`qa/dispatch/T5-models-backend.progress.md`。
- 禁碰：`web/**`、`docs/**`、`AGENTS.md`、`README.md`、`design/**`、`dist/**`、`data/**`。契约有错写进回话，不要改契约。

## 边界

- 不调用任何真实模型地址，测试只用本机桩。不做 git 提交。
