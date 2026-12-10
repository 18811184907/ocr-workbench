# T26 结果（执行者：Claude 分派的助手任务；Codex 隔离环境故障后改派）

## 结论

T26 要求的七项都已做完。verify 与四个浏览器端到端测试全部通过，四张截图已逐张看过：筛选条为单行，标题为 18px，品牌已改为「勘文 OCR」。手机布局仍是 T24 原样，只在 h1 下方多出一行摘要。未提交，未推送。

## 改动文件:行号

- web/management.js:48-55 标题区：h1 后接摘要 span（data-testid=history-summary），删除说明句。
- web/management.js:113-133 识别、类别、时间、经办人加 hxBox 类（标签在框内），类别 placeholder 改为「全部」，经办人首项改为「全部」，新增竖分隔线 hxDivider。
- web/management.js:323 分页文案改为「第 x / y 页」。
- web/management.js:350-363 renderSummary：数字写入 b 元素的 textContent。
- web/management.js:365 query(overrides)：可覆盖筛选值。
- web/management.js:387-419 load：核对筛选为「全部」时，先发同条件、review_status=pending、page_size=1 的请求，再发主查询；该请求失败或返回非法值时只显示「共 N 份」。为「待核对」时 M=N，为「已核对」时只显示 N。加载开始与出错时清空摘要。
- web/management.js:444 经办人下拉重建时首项为「全部」。
- web/management-admin.js:32-34 删除左栏「设置」标题（DOM 一并删除）。
- web/management-admin.js:76-91 child、titleLevel 两个函数：当前分页的标题换成 h1，其余分页降为 h2。
- web/management-admin.js:739 在 select 里调用 titleLevel。
- web/management.css:1160-1290 新增 T26 区块。摘要样式手机共用；其余规则放在 @media(min-width:761px) 内：h1 18px，上传按钮 36px/13px，筛选卡片 padding 10px 12px、gap 8px，搜索框 flex 1 1 200px、min-width 160px、字号 13px，分段内钮 30px 高、左右 12px，hxBox 为 36px 描边框，类别输入框 64px，分隔线、重置、查询都是 36px 且 flex:none。
- web/management.css 删除 hxLead 规则（桌面和手机各一处）、#settings .page-heading 规则（桌面和手机各一处）。
- web/management.css:1606 栏目标题 h1、h2 改为 18px/700。
- web/management.css:2060 当前模型名改为 15px/600。
- web/index.html:6、16-17 title 改为「勘文 OCR」，品牌为「勘文」+「OCR」。
- web/index.html:10、290、293、294 management.css、session.js、management-admin.js、management.js 的 ?v= 升到 20261127a。
- web/session.js:11 登录卡片标题改为「勘文 OCR」，副标改为「文档识别与人工核对」。

## testid/选择器变更

- 新增 data-testid=history-summary，以及类名 .hxSummary、.hxSumTotal、.hxSumPending、.hxBox、.hxCategory、.hxDivider。
- 删除 .hxLead、#settings .page-heading。
- 设置页栏目标题的标签会随分页切换变化（当前分页 h1，其余 h2）。
- history-query 等原有 testid 都保留。

## 测试改动

- web/tests/management.test.cjs:6 假 DOM 增加 replaceChild。
- web/tests/management.test.cjs:304 分页断言改为「第 1 / 1 页」。
- web/tests/management.test.cjs:360 新增两条单测。第一条覆盖摘要的三种核对筛选，以及额外请求的参数、请求失败和主查询失败。第二条检查各分页唯一 h1，以及左栏无「设置」标题。
- web/tests/e2e-history.cjs:43-72 新增 summaryAndRow，在 desktopHistory 中调用。它核对摘要数字与接口 total 一致，表格行数与接口条数一致，分页文案和 h1 字号符合要求，并检查 1536×800、1366×768 下筛选控件的 offsetTop 全部相同。管理员视角共 8 个控件，经办人视角共 7 个；分隔线不计入控件。
- web/tests/e2e-models.cjs:56-60 模型列表页：#settings h1 只有「模型配置」，左栏无标题，当前模型名为 15px/600。
- web/tests/e2e-prototype.cjs:167 登录卡片的标题与副标。
- web/tests/e2e-prototype.cjs:171-173 document.title 与顶栏品牌。
- web/tests/e2e-prototype.cjs:177-179 运行参数页只有一个 h1，文字为「运行参数」，字号 18px。

## 测试命令与结果

- `node --test web/tests/management.test.cjs`：24 条全部通过。
- `node web/tests/verify.cjs`：退出码 0，输出「通过：完整单元测试……」。
- `node web/tests/e2e-history.cjs`：PASS T10，管理员视角在 1536×800 和 1366×768 下均为单行。
- `node web/tests/e2e-prototype.cjs`：PASS。web/tests/e2e-models.cjs 的 modelsFlow 与 web/tests/e2e-mobile.cjs 的 mobileFlow、mobileLoginFlow 都由它调用，同时生成截图。
- 截图已人工查看：history-1536x900、history-1366x768 两张筛选条为单行。这两张由原型流程生成，拍摄时登录的是经办人，所以无经办人筛选；管理员视角的单行由浏览器测试断言保证。settings-1536x900、models-list-1536x900 两张标题为 18px，左栏无「设置」，品牌为「勘文 OCR」。另外看了 history-mobile-390，手机布局未变。

## 未验证项

- 管理员视角的 1366 截图未生成，只有 offsetTop 断言。
- 自定义日期展开后筛选条在桌面上可能折成两行（规格只要求默认状态单行）。日期功能已由浏览器测试验证，但未截图。
- MySQL 后端无需跑：本任务不改后端。

## 裁决

- 手机端也显示摘要；理由：分页已去掉「共 N 份」，不显示摘要手机端就看不到总数；错了代价：加一条 CSS 隐藏即可。
- 设置页 h1 随分页切换；理由：五个分页同时在 DOM 中，全写 h1 会违反整页唯一 h1；错了代价：删掉 titleLevel 一处调用即可还原。
- 桌面新样式全部放在 min-width:761px 内，基础规则不动；理由：基础规则同时作用于手机，改动会影响 T24 手机布局；错了代价：无。
- 待核对计数请求先于主查询发出；理由：保证主查询是最后一次 /documents 请求，原有浏览器测试与单测按「最后一次请求」断言；错了代价：多一次轻量请求（每页 1 条）。
- 单行断言不计分隔线；理由：分隔线不是控件，垂直居中后 offsetTop 必然不同；错了代价：无。
