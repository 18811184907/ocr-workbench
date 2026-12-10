# T24 历史记录页按设计图美化（桌面 + 手机）

工作目录 `e:/大模型/OCR/ocr-app`。先读 AGENTS.md。基线是提交 `615393e`，工作区干净。

## 背景

使用者认为历史记录页不美观，已确认设计图。设计稿源文件（只读参考，不要复制进项目）：

- 桌面：`C:/Users/Hebb/AppData/Local/Temp/claude/7fa434109e1c17f6/87eaab86-c503-43bb-a6af-10067c02ed2e/scratchpad/design1/project/Main.dc.html`
- 手机：同目录 `History-Mobile.dc.html`

设计稿是 HTML，内联样式里有确切的颜色、尺寸、圆角、间距。按它还原「历史记录」页面主体，模板语法（`{{ }}`、`sc-for`、`x-dc`）忽略。

## 范围

只改 `#history` 页面主体。**顶部导航栏、作业台、首页、设置页都不改**（设计稿里的导航栏高亮样式和头像不做）。

## 要做的

1. **标题行**：「历史记录」标题 24px 加一行灰色说明「查看已上传材料的识别与核对进度，点「打开」回到工作台继续核对。」；右侧主按钮「上传新材料」（带加号图标），点击跳到首页上传（复用现有的路由或上传入口，不新增上传逻辑）。
2. **筛选条**：一张白卡片一行排开，窄屏自动换行：
   - 带放大镜图标的搜索框（材料名称，保留 `name="q"`），回车即查询；
   - 核对状态改为分段按钮「全部 / 待核对 / 已核对」，点击立即查询，选中态白底加阴影；
   - 识别状态、上传时间沿用现有下拉选项，前面放短标签「识别」「时间」；
   - 类别：现在是自由文本，保留为输入框，样式与搜索框一致（不要改成写死选项的下拉）；
   - 「重置」文字按钮清空全部筛选并查询；保留 `data-testid="history-query"` 的查询按钮（可做成主按钮放在行尾，或保留但视觉弱化，e2e 依赖它）。
   - 现有的日期自定义范围（historyDates）如果选了「自定义」仍要能用。
3. **表格**：白卡片圆角 12px，表头浅底小字。列：
   - 材料：文件类型色块（PDF 红底、图片蓝底，显示扩展名大写）+ 名称加粗 + 下方灰色小字「类别」；
   - 页数；
   - 识别：彩色小标签带圆点，按 `recognition` 和 `pages_done/pages_failed/page_count` 显示：done →「识别完成」绿；running →「识别中 x/n」蓝；needs →「n 页失败」橙（无失败数时写「需处理」）；
   - 核对：`review_status` 只有材料级，显示「已核对」（绿字）或「待核对」（深色字）；下方细进度条表示识别进度 `pages_done/page_count`，已核对时进度条为绿色满格。不要编造按页核对的数字；
   - 上传时间：`MM/DD HH:mm`，跨年时带年份；
   - 操作：描边按钮「打开」，保留 `data-testid="history-open-<id>"`；管理员可见的其他列（如经办人）保留，放在材料列下方小字或单独一列，自行裁决。
   - 宽度不够时表格横向滚动，不挤压换行。
4. **分页**：并入表格卡片底部：左「共 N 份，第 x / y 页」，右侧上一页、页码、下一页方形按钮。保留现有分页逻辑与 testid。
5. **空状态与提示**：查询中、无结果、出错的提示放在表格卡片内居中显示，文字沿用现有。
6. **手机（≤760px）**：表格改为卡片列表（设计稿 History-Mobile）：每张卡片显示色块、名称（单行省略）、「n 页 · 时间」、识别标签、核对状态和进度条，整卡可点打开；筛选条变为搜索框 + 「更多筛选」按钮（展开其余筛选，沿用现有 historyFilterToggle 的展开逻辑）+ 一整行分段按钮。触控目标 ≥ 44px。
7. **颜色**：沿用现有主色 `#535cf5`、文字 `#242943`、底色 `#f7f8fc`、线 `#e8eaf2`；小号灰字用 `#6b7089`（替代 `#8a8fa5`，仅限历史页内）。状态色按设计稿：绿 `#e8f6ef/#1d7a4d`，蓝 `#eef0ff/#3e46d6`，橙 `#fff3e5/#a65b00`，PDF `#fdecec/#b42318`，图片 `#e9f3ff/#1f5fae`。
8. 新用到的 tabler 图标（如 search、plus、chevron）要在 `web/responsive.css` 补抽取规则（verify.cjs 会检查）；也可以用内联 SVG，二选一保持一致。
9. 改过的 css/js 在 `web/index.html` 的 `?v=` 升到 `20261125a`。

## 完成定义

- 现有 e2e（`web/tests/e2e-prototype.cjs` 的 history 段、`web/tests/e2e-history.cjs`、`web/tests/e2e-mobile.cjs`）继续通过；需要改选择器时同步改测试并在结果里列出。
- e2e 增加断言：分段按钮点「已核对」后只出现已核对材料；识别标签文案与状态一致；手机 390 宽下表格隐藏、卡片可点打开。
- 截图：`history-1536x900`、`history-1366x768`、`history-mobile-390`（沿用现有截图名，覆盖即可）。
- `node web/tests/verify.cjs` 与全部 `*.test.cjs` 通过。沙箱起不了浏览器时交 Claude 运行 e2e，在结果写明。

## 产出与回话

- 每 3 步写 `qa/dispatch/T24-history-restyle.progress.md`；自定取舍记「裁决：决定；理由；错了代价」。
- 结果写到 `--out` 指定文件：结论、改动文件:行号、testid/选择器变更、测试命令与结果、未验证项。不贴源码。

## 文件归属

可改：`web/management.js`（历史页部分）、`web/management-common.js`（仅历史页用到的表格/分页辅助，改动不得影响设置页表格外观）、`web/management.css`、`web/responsive.css`、`web/index.html`（仅 `?v=`）、`web/core.js`（仅新增纯函数，如状态文案、时间格式，需带单测）、`web/tests/e2e-prototype.cjs`、`web/tests/e2e-history.cjs`、`web/tests/e2e-mobile.cjs`、`web/tests/management.test.cjs`、`web/tests/core.test.cjs`、`web/tests/verify.cjs`（仅补断言）。

禁碰：`server/`、`web/vendor/`、`web/workspace.*`、`web/management-admin.js`、`web/management-models.js`、`web/style.css` 中导航栏部分、`config.json`、`.claude/`、`dist/`、设计稿目录。

## 边界

- 不引第三方库，classic script，Chrome/Edge 80+；后端不改。
- 用户数据（材料名、类别、经办人）一律 textContent。不提交、不推送。
