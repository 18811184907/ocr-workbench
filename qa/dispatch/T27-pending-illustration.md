# T27 作业台：未出结果时的识别中插画

工作目录 `e:/大模型/OCR/ocr-app`。先读 AGENTS.md。基线是提交 `473d3f8`，工作区干净（未跟踪的 `docs/figures/` 别碰）。

## 背景

使用者希望作业台右侧文本区在某页还没有识别结果时，不再只显示一行灰字「暂无识别结果，请等待识别完成或处理异常页。」（`web/workspace.js` 约 634 行），而是居中显示一个插画加状态文字。参考图是别家产品的「排队中…」：文档图标，四角取景框，一条扫描线上下移动，下方写状态。**只借鉴思路，不照抄外观**：图形自己画，配色用本项目主色。

## 要做的

1. 当前页没有可显示的结果、且页状态为 `waiting`/`queued`/`recognizing`（以及分段重识别进行中）时，文本区（解析视图，以及连续滚动模式下该页的结果区，如有）显示插画占位：
   - 内联 SVG，约 200×200：四角 L 形取景框（深色 `#242943`）；中间一张文档（白底、主色 `#535cf5` 浅色渐变、几条文字行，右下角一个小圆形印章，体现银行文书），文档后面错开一张浅色纸；一条主色横向扫描线，带向上渐隐的光晕。
   - 扫描线在文档范围内上下往复（CSS animation，约 2.4s，ease-in-out）。`prefers-reduced-motion: reduce` 时停止动画，扫描线停在中间。
   - 插画下方状态文字 14px `#242943`：待识别 →「等待识别…」，排队中 →「排队中…」，识别中 →「识别中…」，分段重识别 →「分段重识别中…」。文字区 `role="status"`、`aria-live="polite"`；SVG `aria-hidden="true"`。
   - 状态变化时文字随之更新（沿用现有轮询/刷新渲染路径，不新增轮询）。
2. 状态为失败、空白、截断等异常且没有文本时，保留现有提示文字逻辑，不显示动画；可以显示同一插画的静态灰色版加原提示文字（自行裁决，记录）。
3. 有结果后正常显示结果，插画消失。
4. 不用 innerHTML：SVG 用 `document.createElementNS` 构建（可在 `web/ui.js` 或 `web/workspace.js` 里写一个小的构建函数）。
5. 改过的 css/js 在 `web/index.html` 的 `?v=` 升到 `20261127b`。手机宽度（390）下插画缩到约 160×160。

## 完成定义

- `node web/tests/verify.cjs` 通过。
- `node web/tests/e2e-prototype.cjs` 通过；新增断言：上传后页面处于排队/识别中时，`#parsed-text` 内出现插画占位（给容器加 `data-testid="pending-illustration"`），状态文字与页状态一致；识别完成后占位消失。mock 模式识别太快时，可在 e2e 服务器侧用已有手段延迟，或直接断言渲染函数（单测）——自行裁决并记录。
- 截图：新增 `workspace-pending-1536x900.png`（截不到真实排队态时可用单测/假 DOM 证明逻辑，并在结果说明）。
- 截图自己看一遍：插画居中、不压住其他控件、不出现滚动条抖动。

## 产出与回话

- 每 3 步写 `qa/dispatch/T27-pending-illustration.progress.md`；自定取舍记「裁决：决定；理由；错了代价」。
- 结果写到 `qa/dispatch/T27-pending-illustration.result.md`：结论、改动文件:行号、测试命令与结果、未验证项。不贴源码。

## 文件归属

可改：`web/workspace.js`、`web/workspace.css`、`web/ui.js`（仅新增构建函数）、`web/core.js`（仅新增纯函数并带单测）、`web/responsive.css`、`web/index.html`（仅 `?v=`）、`web/tests/*.cjs`、截图。

禁碰：`server/`、`web/vendor/`、`web/management*`、`design/`、`config.json`、`.claude/`、`dist/`、`docs/figures/`。

## 边界

- 不引第三方库，classic script，Chrome/Edge 80+；后端不改。不提交、不推送。
