# 派发 T19：识别结果区——表格渲染、分区块卡片、图标工具栏

仓库 `e:\大模型\OCR\ocr-app`，分支 `feat/prototype-system`，不要切分支、不要提交。先读 `AGENTS.md`、`docs/CONTRACT-v2.md`（含修订 12）、`web/vendor/README.md`。

## 背景

使用者对照了另一款文档识别产品：识别出的表格以真正的表格显示，结果按区块分开并标注类型，悬停可复制或纠正，右上角工具是统一的线框图标。我们的「文档解析」视图（`#parsed-text`，`web/workspace.js` 的 `renderText`，`web/core.js` 的 `readingBlocks`）目前把 Markdown 表格当纯文本显示，工具栏用 ☷ ↻ ⧉ ⤓ 等字符。`web/vendor/` 已内置 marked 18.1.1、DOMPurify 3.4.17、tabler-icons 3.49.0，尚未在工作台使用。只借鉴思路，样式沿用本项目现有的浅色、简洁风格，不照搬对方界面。

## 目标

1. **分块（纯函数）**：`web/core.js` 新增 `OCRCore.resultBlocks(text, lexer)`，用 `marked.lexer` 的顶层 token 把页文本分成有序区块 `{type, source, start, end}`：
   - `type`：`title`（全文第一个块，且是不超过 30 字、不含句末标点的短段落，沿用 `readingBlocks` 的短行规则）、`heading`（Markdown 标题；或以「一、」「第X条」开头的短行）、`table`、`text`（段落、列表、引用、代码块等其他内容）。连续空白 token 丢弃。
   - `source` 为该块在原文中的 Markdown 原文，`start`/`end` 为其在页文本中的字符位置（用于编辑定位）。
   - `lexer` 作为参数传入，便于 node 测试（测试里 `require` vendor 的 marked UMD）。
2. **渲染**：`renderText` 改为按区块渲染卡片：
   - 每块一个容器，`marked.parser` 渲染该块 token 后经 `DOMPurify.sanitize` 再插入；DOMPurify 禁止 `img`、`style`、`iframe`、`form`、`input`、`svg`、`math` 标签和 `style` 属性，链接去掉 `href`（不允许外网资源和跳转）。
   - 表格：带细边框、表头加粗浅底、单元格左对齐内边距适中；表格超宽时在自身容器内横向滚动，不撑破页面。
   - 区块类型标签：悬停或键盘聚焦时，区块显示浅色描边，左上角显示「标题」「文本」「表格」小标签；非悬停时不显示边框，阅读时整洁。
   - 悬停操作：区块右上角浮出「复制」「编辑」两个小按钮。「复制」复制该块内容：表格复制成制表符分隔（可直接粘贴进 Excel），其他复制纯文本。「编辑」切到现有编辑模式（`#text-editor`），并选中该块在页文本中的 `start`–`end` 范围、滚动到可见。只读材料（现有只读判断）不显示「编辑」。
   - 字号设置继续作用于结果区（表格字号随正文按比例）。空结果提示保持不变。
   - `readingBlocks` 若不再被使用则删除，并相应更新测试。
3. **图标工具栏**：`web/index.html` 引入 `vendor/tabler-icons` 的 CSS（相对路径，离线），把结果区工具栏与标签页的字符换成图标，保留现有按钮 id、`title`、`aria-label`：
   - `#display-toggle` → `ti-adjustments-horizontal`，`#recognize` → `ti-refresh`，`#copy-text` → `ti-copy`，`#export-txt` → `ti-download`。
   - 标签页「文档解析」→ `ti-file-text` + 文字，「JSON」→ `ti-code` + 文字。
   - 图标按钮统一尺寸（约 32px 点击区）、悬停浅底、颜色与现有次要按钮一致。原件区的上一页、下一页也换成 `ti-chevron-left` / `ti-chevron-right`。
4. **模拟数据**：`server/ocr_client.py` 模拟分支中，文件名含 `table` 时返回一段带 Markdown 表格的模拟结果（表头 + 两行数据 + 一段说明文字），供走查使用；其他模拟行为不变。
5. **契约**：`docs/CONTRACT-v2.md` 第 7 节追加「2026-11-23 修订 13」，写明结果区按区块渲染、DOMPurify 禁用清单、复制表格为制表符分隔、模拟 `table` 文件名约定。`AGENTS.md`、`README.md` 的「修订 12」改为「修订 13」。

## 测试

- `web/tests/core.test.cjs`（或新文件）：`resultBlocks` 覆盖标题判定（短行为 title、长段落不是）、Markdown 标题与「一、」短行为 heading、表格识别、位置 `start/end` 能还原原文、空文本。
- 渲染安全：含 `<script>`、`<img src=x onerror=...>`、`<a href="http://...">`、`style` 属性的输入渲染后不出现这些内容。
- 复制：表格复制结果为制表符分隔、行用换行分隔。
- `node web/tests/verify.cjs` 通过（含资源检查：新引用的 vendor CSS 与字体文件存在、无外网引用）。
- 浏览器走查：`web/tests/e2e-prototype.cjs` 补一步——导入文件名含 `table` 的图片，等识别完成后断言 `#parsed-text table` 存在且有 3 行、悬停区块出现「复制」按钮；并把这一屏加入截图（`p.shot`）。沙箱里起不了浏览器就写好用例，交 Claude 在沙箱外运行。
- 后端：`python -m unittest discover -s server/tests` 通过（模拟分支改动要有用例）。

## 完成定义

- 上述测试通过；前端 classic script、Chrome/Edge 80+；不引入新的第三方库，只用 vendor 中已有的。

## 产出与回话格式

- 每 3 步写 `qa/dispatch/T19-result-view.progress.md`；自定的取舍记「裁决：决定；理由；错了代价」。
- 回话写到 `qa/dispatch/T19-result-view.result.md`：每条目标结论与文件:行号、裁决、测试结果、需 Claude 运行的命令、未验证项。不贴源码。

## 文件归属

- 可改：`web/core.js`、`web/workspace.js`、`web/index.html`、`web/responsive.css`（或现有工作台样式文件）、`web/tests/**`、`server/ocr_client.py`（仅模拟分支）、`server/tests/**`（与模拟分支相关）、`docs/CONTRACT-v2.md`、`AGENTS.md`、`README.md`（仅修订号）、`qa/dispatch/T19-*`。
- 禁碰：`web/vendor/**`、`server/` 其他文件、`design/**`、`dist/**`、`VERSION`、`config.json`、`qa/bench/**`。

## 边界

- 不调用任何真实模型地址；不连非本机数据库；不做 git 提交；只改结果区与工具栏，不改其他页面和整体样式。
