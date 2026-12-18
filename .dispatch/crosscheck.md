# 任务：重复循环备用模型兜底与交叉核验

项目：e:\大模型\OCR\ocr-app。先读 AGENTS.md、docs/plans/2026-12-16-crosscheck.md（设计，照此实现；偏离须记裁决）、docs/CONTRACT-v2.md 中契约修订 23～26 与二维码条目。

## 目标

实现设计文档的 A（重复循环时改用备用模型）、B（银行流水规则核验＋全类别异常字符）、C（按类别开关的双模型比对）、D（界面展示）。

## 完成定义

1. 单测覆盖：
   - A：repetition 与 length_repetition 触发；备用成功时采用、结束原因 loop_fallback、标签带说明；备用仍截断或报错时保留原结果；未配置、配置为版面分析模型、与当前模型相同时不触发；备用调用占用备用模型并发槽。
   - B：Markdown、HTML（含 colspan 附言行、无时间的短信费行如「| 20221205 | 886294464 | 短信费 | -2.00 | 47604.37 |」）、纯文本三种格式解析；余额连续通过与断开；跨页接续；截断页后链重启不误报；表头笔数与合计不符；OCR 前缀噪声表头；日期 5 位、7 位、非法日期；异常字符（如「ת֧」）报出且中文、英文、常见符号不误报；非银行流水类别只跑异常字符；`statement_check` 关闭时不跑余额类检查；人工改字后结果随之变化。
   - C：类别保存与读取 compare_model_id；strategy 固定；比对结果写入与重识别清空；数字串对齐报差异、相同不报；比对失败不影响页状态。
   - 测试数据一律自造，**不得**把演示库里的真实流水文本、账号、户名写进仓库。
2. `python -m unittest discover -s server/tests` 全部通过；`node web/tests/verify.cjs` 通过（改动的前端文件按 verify 规则更新 `?v=` 版本号）。MySQL 测试沙箱连不上时注明，由 Claude 在沙箱外跑。
3. 写只读脚本 `qa/crosscheck/run.py`：读演示配置（路径取环境变量 `QR_DEMO_CONFIG`，同 qa/qrcode/compare.py 的做法）与只读打开演示库，对指定材料 id 输出每页的核验结果到 `qa/crosscheck/out/`（该目录加入 .gitignore——本任务允许改 .gitignore 仅加这一行）。不调用模型。Claude 会在沙箱外对材料 57 运行。
4. 契约 `docs/CONTRACT-v2.md` 新增一个修订号，写清 A、B、C 的行为、警告码、运行参数、类别字段、数据迁移与局限，与代码一致。
5. e2e：在 `web/tests/e2e-prototype.cjs` 加一个场景，演示模式下页面带 check_ 警告时提示区展示与折叠正确（演示模式需能产生示例警告，可用模拟返回里放一张余额不连续的流水表）。沙箱起不了浏览器时写好脚本即可，由 Claude 代跑。

## 产出与回话格式

回话只写：完成情况、关键裁决、测试结果、已知局限、文件:行号清单。不贴源码。

## 文件归属与禁碰

可改：`server/checks.py`（新）、`server/queue_worker.py`、`server/documents.py`、`server/api_v1.py`、`server/runtime_settings.py`、`server/config.py`、`server/categories.py`、`server/db.py`（迁移）、`server/layout_client.py`（仅模拟返回）、`server/admin_api.py`（类别字段）、`server/tests/**`、`web/`（工作台提示区、导出确认、类别编辑页、index.html 版本号）、`web/tests/**`、`qa/crosscheck/**`、`docs/CONTRACT-v2.md`、`.gitignore`（仅加一行）。
禁碰：`deploy/`、`server/_vendor/`、`VERSION`、其他 docs、`design/`。不要 git 提交、不升版本。

## 边界

- Python 3.8 语法，只用标准库；Pillow 只经 pdf_render 取得；不新增依赖。前端 classic script、Chrome/Edge 80+，用户数据一律 textContent。
- 业务 SQL 用 `?` 占位符，经 `server/db.py` 接口；迁移同时支持 SQLite 与 MySQL。
- 日志不得包含图片内容或识别文本。
- 写含中文的文件用 UTF-8，写完跑 AGENTS.md 的 '???' 自检。
- 每 3 步写 `.dispatch/crosscheck.progress.md`；自定取舍记「裁决：决定；理由；错了代价」。
- 不要为过测试放宽断言；不要改与本任务无关的行为。
