# T25 进度

接手说明：原 Codex 任务未产出代码，由 Claude 子智能体接手，工作区基线 615393e。

- [x] 读派发说明、AGENTS.md、设计稿、现有 management-admin/models/common、management.css、相关测试
- [x] core.js 新增纯函数（范围提示、单位、已修改项）+ 单测
- [x] management-admin.js：左侧导航、内容区标题、运行参数卡片/行/开关/保存栏
- [x] management-models.js：标题行、模拟提示条、当前模型突出卡片、其他模型清单
- [x] management.css 末尾「设置页」段、responsive.css 图标规则与窄屏段、index.html ?v=
- [x] 单测与 verify、e2e 断言、截图与目检
- [x] 结果文件

## 裁决

- 裁决：图标用 tabler 字体图标（ti-*），在 responsive.css 末尾补抽取规则；理由：项目已有抽取机制，verify 能校验规则齐全，不必在 JS 里拼 SVG；错了代价：若 T24 改用内联 SVG，合并时换成 SVG 约半小时。
- 裁决：#settings 用 CSS grid 两栏（左侧 aside 含「设置」标题与导航，右侧状态行与分页），状态行 `#settings>.v2Status` 保持为直接子元素；理由：e2e-mobile 依赖该选择器，结构改动最小；错了代价：仅样式调整。

- 会话中断一次后续做；management.test.cjs 改用 aria-label 找「恢复默认」图标按钮，新增 2 条单测，21 项通过。
- 裁决：其他模型清单的「设为当前」只在非当前模型出现，当前卡片不再渲染禁用的 activate 按钮；当前卡片保留禁用的删除图标以维持删除保护提示；理由：设计稿当前卡片只有测试与编辑，删除保护是既有单测要求；错了代价：补回一个按钮。
- 裁决：未给单位的计数项在前端补量词（次、页、块、份、位），只用于显示；理由：设计稿每个输入框都有单位后缀；错了代价：改 core.SETTING_UNITS 一处。
- 第一轮 e2e-prototype 通过；目检后修正：范围与来源之间的分隔点、数字框去掉微调箭头、窄屏保存栏压缩、状态行改为叠在标题行右侧。
- 裁决：状态行（审计查询完成、更新于、错误）放在内容区标题行右侧；理由：放在标题上方会把每页标题推下去，与设计稿不符；错了代价：改两条 CSS。
- 发现：verify.cjs 原图标检查的正则里是一个退格字符（0x08）而不是 ，检查从未生效；已改为 ti-，并把 management-admin/models 纳入扫描。
- 第二轮 e2e-prototype 通过；非设置页截图已 git 还原；结果写入 T25-settings-restyle.result.md。
