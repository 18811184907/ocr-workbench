# T26 页面标题精简、筛选条一行、产品改名

工作目录 `e:/大模型/OCR/ocr-app`。先读 AGENTS.md。基线是提交 `658ef10`。工作区只有未跟踪的 `docs/figures/`（别碰）。

## 背景

使用者看了 T24/T25 的成品，认为标题字号太大、历史页筛选条折成两行，已确认新版设计图（只读参考，不要复制进项目）：

- 历史页：`C:/Users/Hebb/AppData/Local/Temp/claude/7fa434109e1c17f6/87eaab86-c503-43bb-a6af-10067c02ed2e/scratchpad/design1/project/Main.dc.html`
- 设置页：同目录 `Settings-Models.dc.html`、`Settings-Params.dc.html`

使用者屏幕缩放 125%，实际视口约 1536×800 CSS 像素，以此宽度验收。

## 要做的

### 历史记录页（`#history`）

1. 标题区压成一行（`align-items: center`）：左侧 `h1`「历史记录」18px/700，后接灰色 13px 摘要「共 **N** 份 · 待核对 **M** 份」（N 深色加粗，M 主色 `#3e46d6` 加粗）；右侧「上传新材料」按钮高 36px、13px。删掉说明句「查看已上传材料的…」。
   - N = 当前查询结果的 total。M = 同一组筛选条件但核对状态固定为「待核对」的 total：核对筛选为「待核对」时 M=N；为「全部」时额外发一次同条件、review=pending、每页 1 条的列表请求取 total；为「已核对」时只显示「共 N 份」。用现有列表接口和参数，不改后端。额外请求失败时只显示「共 N 份」，不报错。
   - 加载中或出错时摘要不显示旧数字（清空或隐藏）。
2. 筛选条一行：卡片 padding 10px 12px，gap 8px，控件高 36px。
   - 搜索框 `flex: 1 1 200px; min-width: 160px`，字号 13px。
   - 分段按钮内钮高 30px、左右 12px。
   - 识别、类别、时间、经办人改为「标签在框内」：一个 36px 白底描边框内左侧灰字标签，右侧无边框的 select/input（类别输入框宽约 64px，placeholder「全部」）。经办人仍仅管理员可见。自定义日期范围仍要能用。
   - 一条 1×20px 竖分隔线，然后「重置」文字按钮、「查询」主按钮（36px，保留 `data-testid="history-query"`）。
   - 上述控件 `flex: none`，只有搜索框伸缩；1536 与 1366 宽、管理员视角下必须单行，窄于此可换行。手机（≤760px）布局保持 T24 现状不变。
3. 表格底部分页文案改为「第 x / y 页」（总数已在顶部）；无数据时保持现有提示。

### 设置页（`#settings`）

4. 删除左侧导航上方的「设置」大标题（DOM 一并删除）。
5. 右侧栏目标题（模型配置、运行参数、账号管理、审计日志、运行状态等所有子页）改为页面唯一 `h1`，18px/700；原来若是 h2 改为 h1，确保整页只有一个 h1。
6. 模型配置当前模型卡片的模型名 15px/600。

### 全站改名

7. 产品名「银行文档识别」改为「勘文 OCR」：
   - `web/index.html` 的 `<title>` 为「勘文 OCR」；顶栏品牌 `<b>` 为「勘文」，原 `brand-en` 文字改为「OCR」（灰色小字，样式可沿用 brand-en），去掉 `DOCUMENT OCR`；
   - `web/session.js` 登录卡片大标题「勘文 OCR」，副标「文档识别与人工核对」；
   - `design/prototype/` 不改。
8. 改过的 css/js 在 `web/index.html` 的 `?v=` 升到 `20261127a`。

## 完成定义

- `node web/tests/verify.cjs` 通过。
- e2e：`web/tests/e2e-prototype.cjs`、`e2e-history.cjs`、`e2e-mobile.cjs`、`e2e-models.cjs` 通过；需要改选择器或文案断言时同步改并列出。新增断言：
  - 1536×800 与 1366×768 管理员视角下，历史页筛选条所有控件的 `offsetTop` 相同（单行）；
  - 摘要显示「共 N 份」且 N 与列表条数/total 一致；核对筛选为全部时显示「待核对 M 份」；
  - 设置页 `document.querySelectorAll('#settings h1').length === 1`，且不存在左栏「设置」标题；
  - 顶栏品牌为「勘文」+「OCR」，页面标题为「勘文 OCR」。
- 截图覆盖：`history-1536x900`、`history-1366x768`、`settings-1536x900`、`models-list-1536x900`。
- 沙箱起不了浏览器时，写明交 Claude 运行 e2e。

## 产出与回话

- 每 3 步写 `qa/dispatch/T26-titles-compact.progress.md`；自定取舍记「裁决：决定；理由；错了代价」。
- 结果写到 `--out`：结论、改动文件:行号、testid/选择器变更、测试命令与结果、未验证项。不贴源码。

## 文件归属

可改：`web/management.js`、`web/management-admin.js`、`web/management-models.js`、`web/management-common.js`、`web/management.css`、`web/responsive.css`、`web/session.js`（仅品牌文字）、`web/index.html`（品牌文字与 `?v=`）、`web/style.css`（仅顶栏品牌文字相关，如需）、`web/core.js`（仅新增纯函数并带单测）、`web/tests/*.cjs`。

禁碰：`server/`、`web/vendor/`、`web/workspace.*`、`design/`、`config.json`、`.claude/`、`dist/`、`docs/figures/`、设计稿目录。

## 边界

- 不引第三方库，classic script，Chrome/Edge 80+；后端不改。
- 用户数据一律 textContent。不提交、不推送。
