# T24 历史记录页美化：结果

## 结论

已按设计稿重做历史记录页，桌面和手机两套版式都已完成。`node web/tests/verify.cjs` 通过（83 项单测），`e2e-history.cjs` 通过，`e2e-prototype.cjs` 通过（其中包含 e2e-mobile 和 history 段）。截图已人工对照设计稿查看。没有提交，没有改 server/。执行者是 Claude 子智能体，原 Codex 任务一行代码未写。

## 改动文件:行号

- `web/core.js:605-645`：新增四个纯函数。`historyTime` 输出 `MM/DD HH:mm`，跨年时带年份；`historyRecognition` 生成识别标签的文案和色调；`historyProgress` 计算进度百分比；`fileBadge` 给出扩展名和 PDF/图片分类。导出见 `:1058-1061`。
- `web/management.js:12`：导入精简为 `canManage, el, button, values`。
- `web/management.js:24-398`：历史页整段重写，依次为标题行和「上传新材料」按钮、筛选条（搜索框、分段按钮、识别/类别/时间/自定义日期/经办人、重置、查询）、表格卡片（表格、手机卡片列表、状态、空状态、分页）、`load`/`query`。设置页部分未动。
- `web/management.css:709-1381`：文件末尾原有的「历史记录页收紧行距」段整体替换为新的「历史记录页（T24）」段，全部规则带 `#history` 前缀。手机规则在 `:1167` 起的 `@media(max-width:760px)`。
- `web/responsive.css:1308-1311`：新增「历史记录页（T24）」注释段，含 `.ti-plus`、`.ti-search` 两条图标规则。chevron 和 adjustments-horizontal 原来已有规则。
- `web/index.html:9-10,284,294`：`responsive.css`、`management.css`、`core.js`、`management.js` 的 `?v=` 改为 `20261125a`。
- `web/tests/core.test.cjs:177-201`：新增历史页辅助函数单测。
- `web/tests/management.test.cjs`：`:4` 给 mock Element 加了 `style`。`:202-207` 改为核对状态不计入角标，并新增「分段按钮点按即查询、aria-pressed 切换」的断言。`:223` 列标签改为新列名。`:298-318` 新增测试，覆盖状态标签、卡片打开和重置清空全部筛选。
- `web/tests/e2e-history.cjs`：`:5-42` 新增 `expectedTag`、`historyRows`、`segment`、`reviewSegments`。在桌面上依次点「已核对」「待核对」，断言行数与接口一致、核对文案全部一致、识别标签与接口状态一致。`:69-75` 手机断言：表格隐藏、分段按钮常显、触控目标不低于 44px。`:100-110` 新增 `openCard`：390 宽下点卡片打开材料，再回到历史页。`:120-128` 单独运行时先造一份已核对、一份待核对的材料。
- `web/tests/e2e-mobile.cjs:44`：调用 `mobileHistory(b,width,p)`，使卡片打开断言也在手机走查里执行。
- `web/tests/verify.cjs:53-54`：图标规则检查的扫描范围加入 `management.js`。

## testid / 选择器变更

- 保留：`history-query`、`history-filter-toggle`、`history-open-<id>`、`#history .v2Status`、`[name=q|category|recognition|date_preset|from|to|user_id|review_status]`。`review_status` 改为隐藏 input，值由分段按钮设置。
- 新增：`history-upload`、`history-review-all|pending|reviewed`、`history-reset`、`history-card-<id>`（手机卡片）、`history-prev`、`history-next`。
- 改名：筛选表单的类 `.v2Filters` 改为 `.hxFilters`，e2e 已同步。收起状态的类 `is-collapsed` 改为 `hx-collapsed`。表格不再使用 `.v2Table`/`.management-table`，改为 `.hxTable`。表格列 data-label 改为 材料/经办人(仅管理员)/页数/识别/核对/上传时间/操作。
- 筛选按钮文案仍为「筛选」或「筛选 · n」，前面加了图标。

## 测试命令与结果

- `node web/tests/verify.cjs`：tests 83 / pass 83 / fail 0，最后一行为「通过：完整单元测试、自有 JS/CSS/HTML 行长、JS/CJS 语法、DOM id、资源、外网引用与 innerHTML 检查」。
- `node web/tests/e2e-history.cjs`：`PASS T10 desktop presets and mobile history 390/360`。第一次运行在「custom dates fit card 390」失败，原因是手机日期框字号被桌面规则覆盖为 13px。修正后通过。
- `node web/tests/e2e-prototype.cjs`：EXIT=0，`PASS prototype E2E: ... history, 1536x900/1366x768 screenshots`，其中包含 mobileFlow（390/360）。
- 截图（`web/tests/screenshots/proto/`）：已用 Read 查看 `history-1536x900.png`、`history-1366x768.png`、`history-mobile-390.png`、`history-mobile-filters-390.png`。版式与设计稿一致：标题和说明、主按钮、单行筛选卡、分段按钮选中态、文件色块、彩色标签、进度条、表格底部分页；手机上为卡片列表、搜索框加筛选按钮、整行分段按钮。

## 未验证项

- 「上传新材料」按钮的实际跳转没有 e2e 断言。实现方式是点击导航栏 `.nav-link[data-route="home"]`，复用现有路由。
- 「识别中 x/n」标签和多页分页按钮（大于 50 份）没有浏览器实测，只有单测覆盖。演示数据里没有运行中的材料，也不到 50 份。
- 设计稿里经办人一栏的样式没有对应稿，按裁决自定。

## 裁决

- 裁决：历史页改用 `hx*` 前缀类，不再用 `.v2Filters`/`.v2Field`/`.v2Table`/`table()`。理由：通用规则会干扰新版式（手机两列网格、`#history .is-collapsed>:not(.historySearch)`），而且不用改 management-common.js 和设置页共用的规则。错了的代价：management.css 中段（约 545-581、630-691 行）留有几条已不命中的旧 `.historySearch`/`.historyFilterToggle`/`#history .v2Table` 规则。为避免与 T25 冲突暂未删除，合并后可以清理。
- 裁决：「重置」把核对状态也清成「全部」。理由：派发说明写的是「清空全部筛选」。错了的代价：用户如果期望回到默认的「已核对」，需要多点一次。
- 裁决：核对状态不再计入手机「筛选」角标。理由：分段按钮在手机上常显，角标只提示收起的条件。错了的代价：原单测断言 `筛选 · 3` 改成了 `筛选 · 2`。
- 裁决：管理员的经办人单独成一列，放在材料列后；手机卡片写成「n 页 · 时间 · 经办人」。理由：表格可以横向滚动，单列便于扫读。错了的代价：表格最小宽度略增。
- 裁决：手机分段按钮高 44px，设计稿为 36px。理由：派发说明要求触控目标不低于 44px。错了的代价：手机筛选区略高。
- 裁决：`.ti-plus`、`.ti-search` 图标规则不加 `#history` 前缀，写法与已有图标规则一致，放在独立注释段里。错了的代价：没有。
