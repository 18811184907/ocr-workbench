# 任务：v1 浏览器走查移植到 v2，并收尾两个后端遗留

工作目录 `e:\大模型\OCR\ocr-app`。先读 `AGENTS.md`、`docs/CONTRACT-v2.md`（含第 7 节修订 1–4）、`web/tests/e2e-walkthrough.cjs`、`web/tests/r5-e2e.cjs`、`web/tests/e2e-v2.cjs`。

## 目标

1. **走查移植**：v2 删除了 `/api/ocr/page`，v1 走查（`e2e-walkthrough.cjs` + `r5-e2e.cjs`）在 v2 下已无法运行。把它们改为针对 v2 服务运行：启动方式与 `e2e-v2.cjs` 相同（临时配置、`--mock`、`manage.py init` 建管理员并以经办身份登录），其余**全部原有断言保留**——合并与页序、批量 PNG+PDF、失败注入/自动重试/手动重试、确认并下一份、核对提示计数、大小写不一致、Markdown 表格与 DOMPurify、减少动态效果、主题切换、结果视图、字段、修改对照、框选识别、导出与脱敏、快捷键、暂停、四种分辨率深浅截图等。
   - 原来用 Fetch 拦截 `/api/ocr/page` 注入识别结果的地方，改为在 v2 下等价的方式：优先用模拟模式文件名规则（`fail`/`long`/`blank`）；需要指定识别文本的断言，通过 CDP Fetch 拦截 `GET /api/documents/{id}` 与 `GET /api/batches/current` 的响应改写页 `text`/`model_text`，或先识别完成再经 `PUT .../text` 写入指定文本（推荐后者，更贴近真实流程），并在注释中说明。
   - 「刷新后数据仍在」「结束作业后进入新作业（不再清空）」按 v2 语义改写断言，不得删除；每处语义改写在回话中列出。
   - 抽出公共的浏览器/服务启动与登录辅助到 `web/tests/e2e-helpers.cjs`，三个脚本共用；新增 `web/tests/e2e-all.cjs` 依次运行全部走查并汇总。
2. **后端遗留**：
   - 维护锁（`server/maintenance.py`）：超过 2 小时或记录的 pid 不存在时视为残留并自动清除，记应用日志警告；加测试。
   - `queue_worker.py` 的 `last_error` 记录为 `{code,time}`（本地时区 ISO 时间）；加测试。
   - 维护期间上传/重试返回 429 `BUSY` 的 message 统一为「系统维护中，请稍后重试」。

## 完成定义

1. `node web/tests/verify.cjs`、`python -m unittest discover -s server/tests` 全部通过。
2. 走查脚本写好（沙箱内起不了浏览器就不跑），由 Claude 在外部运行 `node web/tests/e2e-all.cjs`。
3. 所有含中文的文件通过 AGENTS.md 的 `???` 自检。
4. 每 3 步追加 `.dispatch/v2-e2e-port.progress.md`，裁决写「裁决：决定；理由；错了代价」。
5. 回话只写结论、改动文件:行号、测试结果、裁决、断言语义改写清单、遗留。

## 文件归属

- 可写：`web/tests/**`、`server/maintenance.py`、`server/queue_worker.py`、`server/api.py`（仅 BUSY 文案）、`server/tests/**`。
- 禁碰：其他文件；`web/` 下产品代码如需改动，写在回话里由 Claude 处理。
