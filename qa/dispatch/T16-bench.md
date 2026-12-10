# 派发 T16：识别速度与准确率实测脚本

仓库 `e:\大模型\OCR\ocr-app`，分支 `feat/prototype-system`，不要切分支、不要提交。先读 `AGENTS.md` 和计划 `docs/plans/2026-11-22-quality-speed.md`。

## 目标

写一个实测脚本 `qa/bench/bench.py`，由 Claude 在沙箱外运行（你在沙箱里只做离线自测，**不得调用任何真实模型地址**）。

1. **输入**
   - 测试文件目录（默认 `e:/大模型/OCR/测试文件`）：PNG/JPG 图片与 PDF。
   - 原文对照 `00-原文对照.md`：按 `## 文件名` 分节，节内 ```` ```text ```` 代码块为原文；「同 01」「第 1 页同 01，第 2 页同 02」这类写法要解析成对应文件的原文。
   - 模型配置：`--profile-db <ocr.db 路径> --profile-id <id>` 从演示库 `model_profiles` 表读取 base_url、model、api_key、prompt、max_tokens、temperature、extra_headers_json、extra_body_json（用 sqlite3 只读打开：`file:...?mode=ro`）。密钥只在内存中使用，不打印、不写入任何输出文件。
2. **模拟前端预处理**（照 `web/media.js` 的行为）
   - 图片：按 `--long-edge` 等比缩放到长边不超过该值；原图是 PNG 且未缩放时保持 PNG，否则转 JPEG 质量 0.92。
   - PDF：每页按 `pdf_long_edge`（`--pdf-long-edge`，默认与 `--long-edge` 相同）渲染后转 JPEG 0.92。
   - 可用 Pillow 与 PyMuPDF（本机已装，qa 脚本不受「后端只用标准库」约束，但不得被 `server/` 导入）。
3. **调用**：直接复用 `server/ocr_client.recognize`（把 `server/` 加入 sys.path），用 `types.SimpleNamespace` 构造配置；`upstream_retries=0`、`timeout_seconds=120`。识别结果先经 `server/tidy.py` 的 `tidy`（若该模块存在，T15 正在并行实现；不存在时跳过并在报告注明）。
4. **组合**：`--concurrency 2,4,6` 与 `--long-edge 2560,2000,1600` 的笛卡尔积，每个组合跑一遍全部页面；用线程池模拟并发。组合之间 `--pause` 秒（默认 20）间隔，避免连续触发限流。遇 HTTP 429 记一次并按指数退避重试，最多 3 次，重试次数计入结果。
5. **指标**（每页与每组合）
   - 单页耗时、组合总墙钟时间、平均与 P90 单页耗时、429 次数、失败数、`completion_tokens`、`finish_reason`。
   - 准确率：识别文本与原文去掉空白、Markdown 表格符号（`|`、`-` 组成的分隔行）后，用 `difflib.SequenceMatcher` 的 ratio；同时报告「漏字率」= 原文中未匹配字符数 / 原文字符数。
6. **输出**：`qa/bench/results/<时间戳>.json`（逐页明细，不含密钥与图片）和 `qa/bench/results/<时间戳>.md`（每组合一行的汇总表，按总耗时排序，并标出准确率比最佳组合低 2 个百分点以上的组合）。`qa/bench/results/` 加入 `.gitignore`。
7. **参数**：`--files` 只跑指定文件、`--dry-run` 不调用模型只跑预处理并打印每页图片字节数与尺寸（你用它做离线自测）、`--limit-calls N` 调用总数上限（默认 120，超过即停并在报告注明）。

## 离线自测

- `--dry-run` 跑通全部测试文件。
- `qa/bench/test_bench.py`（unittest）：原文对照解析（含「同 01」「第 n 页同 xx」）、准确率函数（相同文本 1.0、删一段后漏字率正确）、预处理尺寸与格式、密钥不出现在输出文件中（用假的 recognize 与临时目录）。

## 完成定义

- `python -m unittest qa/bench/test_bench.py` 通过；`python qa/bench/bench.py --dry-run` 通过。
- 脚本用 Python 3.12 即可（qa 工具，不进便携包）。

## 产出与回话格式

- 每 3 步写 `qa/dispatch/T16-bench.progress.md`；自定的取舍记「裁决：决定；理由；错了代价」。
- 回话写到 `qa/dispatch/T16-bench.result.md`：结论、文件:行号、裁决、Claude 运行时要用的完整命令行、未验证项。不贴源码。

## 文件归属

- 可改：`qa/bench/**`（新）、`.gitignore`（只加一行 `qa/bench/results/`）、`qa/dispatch/T16-*`。
- 禁碰：`server/**`、`web/**`、`docs/**`、`AGENTS.md`、`README.md`、`dist/**`、`config.json`、测试文件目录。

## 边界

- 不调用任何真实模型地址；不连非本机数据库；不做 git 提交。
