# T25 设置页按设计图美化（运行参数、模型配置、导航）

工作目录 `e:/大模型/OCR/ocr-app-t25`（git 工作树，分支 `feat/t25-settings-restyle`，基线 `615393e`）。先读 AGENTS.md。另一路 Codex 正在主工作树并行改历史记录页（T24），之后由 Claude 合并：本任务**不要碰历史页的代码和样式**，CSS 新规则集中写在 `web/management.css` 末尾一个「设置页」注释段里、或用 `.v2Settings` 等设置页专属前缀，减少合并冲突。只改本工作树，不要访问或修改 `e:/大模型/OCR/ocr-app`。

## 背景

使用者确认了设计图。设计稿源文件（只读参考，不要复制进项目）：

- 运行参数：`C:/Users/Hebb/AppData/Local/Temp/claude/7fa434109e1c17f6/87eaab86-c503-43bb-a6af-10067c02ed2e/scratchpad/design1/project/Settings-Params.dc.html`
- 模型配置：同目录 `Settings-Models.dc.html`

按内联样式还原颜色、尺寸、圆角、间距，模板语法（`{{ }}`、`sc-for`、`sc-if`、`x-dc`）忽略。设计稿里的数据是演示样例，以接口真实数据为准。

## 范围

只改 `#settings` 页面主体。顶部导航栏、作业台、首页、历史记录页不改。

## 要做的

1. **设置导航**：顶部 5 个标签（模型配置、运行参数、账号管理、审计日志、运行状态）改为左侧竖向导航，宽约 220px，上方是「设置」大标题。每项带图标（tabler 或内联 SVG，与 T24 选择保持一致），选中项白底、描边、主色文字，`aria-current="page"`。保留 `data-testid="admin-tab-<name>"` 与现有切换逻辑。窄屏（≤760px）导航变为横向可滚动的一行，放在内容上方。
2. **内容区标题**：每个分页顶部有 20px 小标题 + 一行灰色说明（运行参数：「保存后立即生效，不需要重启服务。被环境变量锁定的项不可修改。」；模型配置：沿用现有说明「模型须支持图片输入。识别并发、超时、重试在运行参数中设置。」）。
3. **运行参数**：
   - 分组改为白卡片：卡片头是组名（识别调用、页图与文件、用量限额、账号与安全；组名可沿用现有文案，自行裁决）+ 灰色小注。
   - 每项一行：左边名称（加粗 14px）+ 下方灰字「范围与默认值」（由现有 low/high/default/单位生成，例：「10–1800，默认 180」）；右边固定宽约 200px 的输入框，单位放在框内右侧浅底后缀；最右是「恢复默认」图标按钮（title 与 aria-label 都写「恢复默认」；api_key 场景沿用「清除密钥」文案）。
   - 状态标记：值与已保存值不同 → 名称旁「已修改」蓝色小标签，输入框描边变主色浅色；被环境变量锁定 → 「环境变量锁定」灰标签，输入框置灰禁用；来源信息（现在的「来源：默认值」）收进灰字或 title，不再单独占一行。
   - 校验错误：输入框描边红色，灰字位置显示错误原因（沿用现有校验文案），`aria-invalid` 行为不变。
   - 布尔项（密码同时包含字母与数字）用开关样式（`role="switch"`、`aria-checked`），保留原控件 testid。
   - 底部固定保存栏（position: sticky; bottom: 0）：左侧「已修改 N 项：名称、名称」（无修改时写「没有未保存的修改」，保存按钮禁用），右侧「放弃修改」（恢复为已保存值）和主按钮「保存设置」（保留 `data-testid="settings-save"`）。保存成功提示沿用现有文案。
   - 现有「测试模型」按钮（`settings-test-model`）若仍在此页，放到识别调用卡片头右侧。
   - 不新增设置项；设计稿里的「输出上限」属于模型配置，运行参数页不要加。
4. **模型配置**：
   - 标题行右侧主按钮「新增模型」（保留 `model-add`）。
   - 模拟模式提示改为黄色提示条（带警示图标，`role="status"`），只在模拟模式出现，文案沿用。
   - **当前使用的模型**单独一张突出卡片（主色浅描边加外发光）：图标块、模型名称加绿色「当前使用」标签，下方一行元信息「协议 · 模型 · 密钥 已配置/未配置 · 调用地址（未配置时写未配置调用地址）」；提示词含 `<|grounding|>` 时显示「带坐标定位」蓝色标签。右侧「测试连接」「编辑」按钮。测试结果显示在卡片内（沿用现有结果展示）。
   - **其他模型**列成一张卡片里的清单：每行名称 + 可选「带坐标定位」标签 + 灰色元信息；右侧「设为当前」描边按钮，测试连接、编辑、删除为图标按钮（title 和 aria-label 写中文名，删除图标红色，删除确认逻辑不变）。
   - 保留全部 `model-*` testid（card/edit/test/activate/delete 等）。新增/编辑表单的弹层或展开区样式顺带对齐（白卡片、输入框 38px 高、圆角 8px），字段和逻辑不改。
5. **账号管理、审计日志、运行状态**：本次只套新的内容区标题和白卡片容器、统一输入框与按钮尺寸，内部结构不改。
6. **颜色**同 T24：主色 `#535cf5`/深 `#3e46d6`、浅 `#eef0ff`，文字 `#242943`，次要文字 `#575c73`，灰字 `#6b7089`，线 `#e8eaf2`，绿 `#e8f6ef/#1d7a4d`，橙 `#fff7ea/#7a4a00`，红 `#b42318`。
7. 新用到的 tabler 图标补 `web/responsive.css` 抽取规则；改过的 css/js 在 `web/index.html` 的 `?v=` 升到 `20261125b`。

## 完成定义

- 现有 e2e（`e2e-prototype.cjs` 的设置与角色段、`e2e-models.cjs`、`e2e-mobile.cjs`）继续通过；改选择器时同步改测试并在结果列出。
- e2e 增加断言：改一项参数后保存栏显示「已修改 1 项」，点「放弃修改」后恢复原值；当前使用模型在突出卡片中、其他模型在清单中；经办人仍看不到设置导航。
- 截图（覆盖同名）：`settings-1536x900`、`settings-1366x768`、`models-list-1536x900`、`models-list-1366x768`、`settings-mobile-390`。
- `node web/tests/verify.cjs` 与全部 `*.test.cjs` 通过。沙箱起不了浏览器时交 Claude 运行 e2e，在结果写明。

## 产出与回话

- 每 3 步写 `qa/dispatch/T25-settings-restyle.progress.md`；自定取舍记「裁决：决定；理由；错了代价」。
- 结果写到 `--out` 指定文件：结论、改动文件:行号、testid/选择器变更、测试命令与结果、未验证项。不贴源码。

## 文件归属

可改：`web/management-admin.js`、`web/management-models.js`、`web/management-common.js`（仅设置页用到的部分，不得改变历史页外观）、`web/management.css`（设置页部分）、`web/responsive.css`、`web/index.html`（仅 `?v=`）、`web/core.js`（仅新增纯函数并带单测）、`web/tests/e2e-prototype.cjs`、`web/tests/e2e-models.cjs`、`web/tests/e2e-mobile.cjs`、`web/tests/management.test.cjs`、`web/tests/core.test.cjs`、`web/tests/verify.cjs`（仅补断言）。

禁碰：`server/`、`web/vendor/`、`web/workspace.*`、`web/management.js` 中历史页部分、`web/style.css` 导航栏部分、`config.json`、`.claude/`、`dist/`、设计稿目录。

## 边界

- 不引第三方库，classic script，Chrome/Edge 80+；后端不改，接口不变。
- 用户数据与模型名称一律 textContent；密钥永不回显。不提交、不推送。
