# 识别质量与速度优化计划（2026-11-22）

## 背景与证据

使用者用演示站（GLM-4V-Flash，单页输出上限 1024 token）跑了测试文件，Claude 查库得出：

- 06 长文本：原文 8 段只返回 6 段，`finish_reason=stop`，`completion_tokens=918`（上限 1024），页状态为「完成」。仅凭 `finish_reason=length` 判断截断会漏掉这种情况。
- 02 报销单：表格「合计」行被模型放到空行之后、缺开头的 `|`，脱离表格。
- 速度：6 页 PDF 从建材料到全部完成 50 秒；上传与排队约 3 秒，模型每页 12–18 秒，并发 2。瓶颈在模型。

使用者已确认：不加版面分析模型；本轮做三项（防静默丢内容、格式自动修正、实测提速参数）；实测可调用智谱接口。

## 任务

| 任务 | 执行 | 依赖 | 文件 |
|---|---|---|---|
| T15 识别结果后处理 | Codex | 无 | `server/ocr_client.py`、`server/queue_worker.py`、新 `server/tidy.py`、`server/tests/test_tidy.py`、相关测试、`docs/CONTRACT-v2.md`（修订 11） |
| T16 速度与准确率实测脚本 | Codex 写脚本，Claude 在沙箱外运行 | 无 | 新 `qa/bench/**` |
| T17 定默认值与报告 | Claude | T16 | `server/config.py`、`server/runtime_settings.py`（只改默认值）、`qa/bench/report.md` |

## 设计要点

- **接近上限**：OpenAI 协议返回 `usage.completion_tokens`、Anthropic 返回 `output_tokens`；当 `completion_tokens >= 0.85 × max_tokens` 且模型报告正常结束时，页状态记 `truncated`，`finish_reason` 记 `near_limit`。界面沿用「可能截断」。
- **格式修正**（`tidy`）：只动格式不动文字。去掉整段包裹的 Markdown 代码块标记；去掉首行「以下是识别结果」类引导语；把紧跟表格、列数相同的游离表格行并回表格；去行尾空白；连续空行压成一行。任何非空白字符除上述标记外不得删除，用测试断言。
- **实测**：用 `e:/大模型/OCR/测试文件` 和 `00-原文对照.md`，按并发 2/4/6、图片长边 2560/2000/1600 组合，记录每页耗时、总耗时、429 次数、与原文的字符相似度。

## 你没提但我替你想到的

- 后处理后的文本同时写入 `model_text` 与 `text`，不另存原始输出，避免改动「是否人工改过」的判断逻辑；代价是看不到模型原样输出，测试保证只改格式。
- 智谱免费模型有并发限制，并发调高可能 429；默认值以行内模型为目标保守取值，实测结论写进报告供部署时参考。
- GLM-4V-Flash 的 `max_tokens` 上限是 1024（实测 4096 返回 1210 参数非法），备用模型配置保持 1024。
