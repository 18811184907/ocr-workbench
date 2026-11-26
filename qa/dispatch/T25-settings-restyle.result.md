# T25 结果：设置页按设计图美化

## 结论

完成定义全部满足。运行参数、模型配置和设置导航已按设计稿重做，账号管理、审计日志、运行状态套上了新的内容区标题、白卡片和统一的控件尺寸。`node web/tests/verify.cjs`（共 84 项单测）与 `node web/tests/e2e-prototype.cjs`（含 models 与 mobile 流程）实测通过。5 张指定截图已重新生成并逐张看过。原 Codex 任务没有产出，本次由 Claude 分派的助手接手完成，中途会话中断过一次，之后在原工作树续做。未提交，未改 server/。

## 改动文件:行号

- `web/core.js:498-544`：新增纯函数 `settingUnit`、`settingRangeText`、`changedSettings` 和 `SETTING_UNITS`，并在导出处加三项。
- `web/management-admin.js`
  - 32-73：左侧 aside（「设置」标题加竖向导航，每项带图标），设置了 `aria-current`；`paneHead` 生成各分页的标题和说明。
  - 356-660：运行参数整段重写，包括 `refreshSettings`（400）、`settingRow`（445）、`modelTestButton`（549）、`renderSettings`（587）和提交处理（630）。
  - 运行状态分页底部原来那行「每 30 秒刷新」移进了标题说明。
- `web/management-models.js`
  - 11-24：`icon` 和 `iconButton`。
  - 30-53：标题行（含「新增模型」）和黄色模拟提示条。
  - 153-284：`renderList` 拆成当前卡片和其他模型清单，`renderModel` 支持两种版式。
  - 新增/编辑表单的字段和逻辑都没动。
- `web/management.css:803-1602`：文件末尾的「设置页（T25）」段，所有选择器都以 `#settings` 开头，760px 以下窄屏的规则在同一段内。
- `web/responsive.css:1309-1316`：补了 7 个 tabler 图标规则（activity、alert-triangle、cpu、plug-connected、plus、trash、users）。
- `web/index.html:9-10,284,292-293`：core.js、management-models.js、management-admin.js、management.css、responsive.css 的 `?v=` 改为 `20261125b`。management-common.js 没改。
- 测试文件
  - `web/tests/core.test.cjs:177`：新增 1 条。
  - `web/tests/management.test.cjs`：「恢复默认」改按 aria-label 查找（两处），新增 2 条（293、321）。
  - `web/tests/e2e-prototype.cjs:176-187`：设置段加了断言，经办人一行也补了断言。
  - `web/tests/e2e-models.cjs:53-55`。
  - `web/tests/e2e-mobile.cjs:47-48`。
  - `web/tests/verify.cjs:53-54`。
- 截图：settings-1536x900、settings-1366x768、models-list-1536x900、models-list-1366x768、settings-mobile-390 已覆盖。models-add-* 和 settings-mobile-360 也属设置页，一并更新了。端到端测试 顺带重生成的历史页和作业台截图已用 git 还原，避免和 T24 冲突。

## testid 与选择器变更

- 保留不变：`admin-tab-*`、`setting-<key>`、`source-<key>`、`settings-save`、`settings-test-model`，以及全部 `model-*`（card、edit、test、activate、delete、add、form、field、result 等）。
- 新增
  - `settings-dirty-summary`：保存栏左侧文案。
  - `settings-discard`：放弃修改。
  - 行状态属性 `.v2SettingRow[data-changed|data-locked|data-invalid]`。
  - `.model-current` 和 `.model-others`（aria-label 分别为「当前使用」「其他模型」）。
  - `.v2SettingsSide`、`.v2AdminTab`。
- 行为变化
  - 导航由 `aria-pressed` 改为 `aria-current="page"`。
  - 「恢复默认」改成图标按钮，aria-label 和 title 都是「恢复默认」，没有文字内容。
  - 当前使用的模型不再渲染禁用的 `model-activate-<id>`；其他模型照常有。
  - 「设为当前使用」改名为「设为当前」。
  - 列表里的测试结果显示在各自卡片内（`.model-card-result`），不再写到页顶。
- `#settings>.v2Status` 仍是 #settings 的直接子元素，`web/tests/e2e-mobile.cjs` 依赖这一点。
- `.v2SettingRow>.btn` 仍然存在（就是恢复默认按钮），driver 里的单行断言照常生效。

## 测试命令与结果

- `node web/tests/verify.cjs`：84 项单测通过（通过 84、失败 0），最后一行输出「通过：完整单元测试、自有 JS/CSS/HTML 行长、JS/CJS 语法、DOM id、资源、外网引用与 innerHTML 检查」。
- `node web/tests/e2e-prototype.cjs`（按 `e2e.lock` 规则跑了两轮，均 exit 0）：最后一行输出 `PASS prototype E2E: forced passwords, roles/settings errors, ... 1536x900/1366x768 screenshots`。
- 新增的 端到端测试 断言
  - 改一项后保存栏显示「已修改 1 项：模型超时」，该行带「已修改」标签。
  - 布尔项的 role 是 switch。
  - 保存栏在视口内。
  - 点「放弃修改」后值恢复为 180，文案变为「没有未保存的修改」，保存按钮禁用。
  - 当前模型在 `.model-current` 中，内置模型在 `.model-others` 中。
  - 经办人看不到 `#settings .v2AdminTabs`。
  - 窄屏下 5 个导航项排在同一行。
- 另用临时脚本在 1366x768 下截了账号、审计、状态和参数校验错误四个页面，逐张看过（未入库）。

## 未验证项

- 被环境变量锁定的参数：端到端测试 环境没有锁定项，只有单测覆盖（灰标签、禁用）。
- 「带坐标定位」标签和外部服务标签：端到端测试 数据里没有这类模型，只有单测覆盖。
- 窄屏 360 宽的截图已生成，没有细看。
- 没有在 Edge 80 等旧内核上实测。开关样式依赖 `appearance:none` 下 checkbox 的 `::before`，Chromium 内核支持。
- 后端测试没有跑，本次没改 server/。

## 裁决

- 裁决：图标用 tabler 字体（ti-*），规则补在 responsive.css。理由：项目已有抽取机制，verify 能校验规则是否齐全。错了的代价：如果 T24 改用内联 SVG，合并时替换约半小时。
- 裁决：#settings 用 grid 两栏布局，状态行叠在内容区标题行右侧。理由：不把各分页标题往下推，同时保留 `#settings>.v2Status`。错了的代价：改两条 CSS。
- 裁决：当前模型卡片不渲染「设为当前」按钮，但保留禁用的删除图标。理由：设计稿上当前卡片只有测试和编辑两个按钮，删除保护提示是既有单测的要求。错了的代价：补回一个按钮。
- 裁决：服务端没给单位的计数项，由前端补量词（次、页、块、份、位），只用于显示。理由：设计稿上每个输入框都有单位后缀。错了的代价：改 core 里的 `SETTING_UNITS`。
- 裁决：来源信息收进灰字，排在范围之后，用「·」分隔。理由：现有单测要求页面文本里有「来源：…」，放进 title 会让这条断言不再成立。错了的代价：改成 title 并调整单测。
- 发现：verify.cjs 原来的图标检查正则里是一个退格字符（0x08），不是 `\b`，所以这项检查从未生效。已改为 `\bti-`，并把 management-admin.js 和 management-models.js 纳入扫描，现已通过。
