# 派发 T15：识别结果后处理（接近上限判截断、格式自动修正）

仓库 `e:\大模型\OCR\ocr-app`，分支 `feat/prototype-system`，不要切分支、不要提交。先读 `AGENTS.md` 和计划 `docs/plans/2026-11-22-quality-speed.md`。

## 目标

1. **接近上限判截断**
   - `server/ocr_client.py` 的 `recognize` 已返回 `(text, finish, usage)`，`usage` 含 `completion_tokens`。
   - `server/queue_worker.py:224-225` 目前丢弃 usage，只在 `finish == 'length'` 时记 `truncated`。改为：`finish == 'length'` 照旧；否则若 usage 有 `completion_tokens` 且 `>= 0.85 × config.max_tokens`，状态记 `truncated`、`finish_reason` 记 `near_limit`。阈值写成模块常量。
   - 局部识别（region）路径如果也判断截断，同样处理；没有就不动。
   - 模拟模式行为不变。
2. **格式自动修正**：新建 `server/tidy.py`，提供 `tidy(text) -> str`，在 worker 写库前对模型文本调用一次，结果同时写入 `model_text` 与 `text`（沿用现有写法）。局部识别结果也走 `tidy`。规则只改格式、不改文字：
   - 整段被一对 Markdown 代码块标记包裹（开头 ```` ```markdown ````、```` ```md ````、```` ```text ```` 或 ```` ``` ````，结尾 ```` ``` ````）时去掉这对标记；正文中间的代码块不动。
   - 首个非空行若是引导语（如「以下是识别结果：」「识别结果如下：」「以下是图片中的文字：」，长度 ≤ 30 且以冒号结尾，匹配「以下是」「如下」「识别结果」之一），删除该行。
   - 表格修复：Markdown 表格（含分隔行 `|---|`）结束后，若隔着至多一行空行出现一行含 `|` 的文本，按 `|` 拆分（去掉首尾空单元格）后单元格数等于表头列数，则补齐首尾 `|` 并接回表格、删除中间空行。例：`合计 |  |  |  | 2390.30 |` 在 5 列表格后应变为 `| 合计 |  |  |  | 2390.30 |` 并紧接上一行。
   - 每行去掉行尾空白（含 Markdown 两空格硬换行）；连续 3 个及以上换行压成 2 个；首尾空白去掉。
   - 不做繁简转换、不改标点、不合并段落。
   - 输入为空或全空白时原样返回去空白结果，空结果仍判 `empty`。
3. **契约**：`docs/CONTRACT-v2.md` 第 7 节末尾追加「2026-11-22 修订 11」，写明 `finish_reason` 新值 `near_limit`、判定规则与阈值、`tidy` 的规则清单与「只改格式」原则。`AGENTS.md` 与 `README.md` 里「修订 10」字样改为「修订 11」。
4. **测试**
   - 新 `server/tests/test_tidy.py`：每条规则至少一个正例和一个不应改动的反例（如正文中间的代码块、普通含 `|` 的句子、列数不符的行）；用演示站真实输出样例（见下）断言修复结果；性质测试：对一组输入，`tidy` 前后去掉空白、反引号、`|`、`-` 后，输出的字符序列是输入的子序列，且被删的只有引导语行。
   - worker 测试：用假的 recognize 返回 `completion_tokens` 为 `0.9 × max_tokens` 且 `finish='stop'`，断言页状态 `truncated`、`finish_reason='near_limit'`；`0.5 ×` 时为 `done`；usage 为 None 时为 `done`。
   - 两种后端都要跑：SQLite 你跑；MySQL 由 Claude 跑（沙箱可能连不上 3307，连不上就在回话里说明）。

真实输出样例（报销单，表格后「合计」行脱离）：

```text
| 序号 | 日期       | 事由           | 类别   | 金额（元） |
| ---- | ---------- | -------------- | ------ | --------- |
| 5    | 2026-11-05 | 北京至长沙高铁 | 交通费 | 649.00   |

合计 |  |  |  | 2390.30 |

大写金额：贰仟叁佰玖拾元叁角整  
```

## 完成定义

- `python -m unittest discover -s server/tests` 全部通过（SQLite）。
- `node web/tests/verify.cjs` 通过。
- 兼容 Python 3.8（不用 3.9+ 语法与标准库新函数）。

## 产出与回话格式

- 每 3 步写 `qa/dispatch/T15-tidy-nearlimit.progress.md`；自定的取舍记「裁决：决定；理由；错了代价」。
- 回话写到 `qa/dispatch/T15-tidy-nearlimit.result.md`：每条目标的结论与文件:行号、裁决、测试结果、未验证项。不贴源码。

## 文件归属

- 可改：`server/tidy.py`（新）、`server/queue_worker.py`、`server/ocr_client.py`（仅当需要）、`server/tests/test_tidy.py`（新）、`server/tests/test_fix2_worker.py` 或其他 worker 相关测试、`docs/CONTRACT-v2.md`、`AGENTS.md`、`README.md`（仅改修订号）、`qa/dispatch/T15-*`。
- 禁碰：`server/db.py`、`server/_vendor/**`、`server/config.py`、`server/runtime_settings.py`、`web/**`、`qa/bench/**`、`dist/**`、`config.json`。

## 边界

- 不调用任何真实模型地址；不连非本机数据库；不做 git 提交。
