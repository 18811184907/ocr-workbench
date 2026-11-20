# 派发 T10：历史记录筛选区调整（时间范围预设、手机端折叠与字号）

仓库 `e:\大模型\OCR\ocr-app`，分支 `feat/prototype-system`，不要切分支、不要提交。先读 `AGENTS.md`、`qa/dispatch/T9-mobile.md`（上一轮移动端约束仍有效）。

## 背景

使用者在 iPhone 微信内置浏览器里看历史记录页，提出三个问题：
1. 筛选区输入框、下拉框的字明显比标签大，整体不协调；行距偏松。现状：`web/management.css` 约 535–543 行在 ≤760px 下把 `.v2Field input/select` 设成 16px（防 iOS 聚焦放大），标签 12px，内边距 9px 10px。
2. iOS 上两个日期框撑出卡片右边界（iOS 原生日期控件有固有最小宽度），且空值时不显示任何提示。
3. 希望手机上查询区可以折叠；并质疑是否需要开始、结束两个日期。

## 目标

### A. 时间范围改为预设下拉（桌面与手机统一）
- 去掉「开始日期」「结束日期」两个常驻字段，换成一个「上传时间」下拉：全部（默认）、今天、近 7 天、近 30 天、近 3 个月、自定义。
- 选「自定义」时才显示起止两个日期框（同一行，中间「至」）；切回其他选项时隐藏并清空。
- 发给后端的参数仍是现有的 `from`、`to`（`YYYY-MM-DD`，本地日期），后端不改。「近 7 天」= 含今天在内的 7 天：from = 今天 − 6 天，to = 今天；「今天」from = to = 今天；「近 3 个月」from = 今天往前 3 个自然月的同一天（月末不存在时取该月最后一天）；「全部」不传。
- 计算放进 `web/core.js` 的纯函数 `historyDateRange(preset, today)`（today 为 Date，返回 `{from, to}` 或 `{}`），导出并在 `web/tests/core.test.cjs` 补正反例：每个预设、月末边界（如 5 月 31 日的近 3 个月）、跨年、自定义只传一端、非法预设返回 `{}`。
- `management.js` 的 `query()` 改为用该函数生成 from/to；自定义时直接取两个日期框的值（可只填一个）。

### B. 手机端（≤760px）字号与间距
- 在 `web/index.html` 的 viewport 加 `maximum-scale=1`（iOS 据此不在聚焦输入框时自动放大，用户仍可双指缩放），然后把手机端筛选区输入框、下拉框字号改为 14px，标签 13px，控件高度统一约 38px（内边距 8px 10px），字段纵向间距约 10px，标签与控件间距 6px。
- 日期框：`-webkit-appearance: none; appearance: none; display: block; width: 100%; min-width: 0; min-height: 38px; box-sizing: border-box`，保证在 360/390 宽度下不越出卡片。
- 查询按钮高度 40px，字号 15px。
- 同样的字号规则作用于设置页手机端表单（运行参数、模型表单、账号），保持全站一致；但不要动工作台文本编辑区和桌面端。

### C. 手机端查询区折叠
- ≤760px 时，筛选区默认收起，只显示一行：「材料名称」搜索框（占满剩余宽度）+「筛选」按钮（带已启用条件数，如「筛选 · 2」，条件数不含材料名称、不含默认值：核对状态默认「已核对」不计数）。点「筛选」展开其余条件和查询按钮，再点收起。展开状态只存在内存。
- 在名称框内按回车直接查询。
- 桌面端（>760px）始终展开，不显示「筛选」按钮，外观不变（除 A 项把两个日期换成一个下拉外）。
- 实现方式：给表单加一个类（如 `is-collapsed`）由 JS 切换，CSS 在 ≤760px 媒体块里隐藏非首字段；「筛选」按钮默认 `display:none`，仅媒体块内显示。不要用行内样式。

## 完成定义

- `node web/tests/verify.cjs` 通过（含新单元测试与行长检查）。
- `web/tests/e2e-prototype.cjs` 或 `e2e-mobile.cjs` 补断言：桌面历史页「上传时间」选「近 7 天」后查询，请求带正确 from/to（可通过结果或拦截 `fetch` URL 判断）；选「自定义」出现两个日期框；手机 390 宽下筛选区默认收起、点「筛选」展开、日期框（自定义时）右边界不超出筛选卡片；手机下输入框计算字号为 14px。截图 `history-mobile-390.png`、`history-mobile-filters-390.png`（展开态）。
- 沙箱里起不了浏览器就不跑，回话说明，由 Claude 在沙箱外运行。

## 产出与回话格式

- 每完成 3 步写 `qa/dispatch/T10-history-filter.progress.md`；自定取舍记「裁决：决定；理由；错了代价」。
- 回话只写：每条目标的处理结论与文件:行号、裁决、未验证项。不贴源码。

## 文件归属

- 可改：`web/core.js`、`web/management.js`、`web/management-common.js`（如需给 inputField 加可选参数）、`web/management.css`、`web/responsive.css`（仅 ≤760px 媒体块）、`web/index.html`（只改 viewport 与版本号：把所有 `?v=20261119a` 改为 `?v=20261119b`）、`web/tests/**`、`qa/dispatch/T10-history-filter.progress.md`。
- 禁碰：`web/vendor/**`、`server/**`、`docs/**`、`AGENTS.md`、`README.md`、`design/**`、`dist/**`、`config*.json`；`responsive.css` 顶部的 zoom 缩放规则；桌面端其他视图的样式。

## 边界

- 不调用任何真实模型地址；不做 git 提交；不改后端接口。
