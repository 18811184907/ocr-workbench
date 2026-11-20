- **工作台**：已实现默认文本、原件/文本切换、横向缩略条、可视区高度分配、底栏占位、标题省略及 40×40 工具按钮。[responsive.css:811](/E:/大模型/OCR/ocr-app/web/responsive.css:811)、[index.html:171](/E:/大模型/OCR/ocr-app/web/index.html:171)、[workspace.js:14](/E:/大模型/OCR/ocr-app/web/workspace.js:14)。
- **历史记录**：沿用表格数据生成手机卡片，补充字段标签；筛选区两列，查询按钮整行。[management.js:105](/E:/大模型/OCR/ocr-app/web/management.js:105)、[management.css:516](/E:/大模型/OCR/ocr-app/web/management.css:516)。
- **设置**：已加入页签横向滚动、表格容器滚动和单列表单。[management.css:487](/E:/大模型/OCR/ocr-app/web/management.css:487)。
- **通用**：已加入输入字号、对话框尺寸与滚动、登录卡片留白和用户菜单宽度约束。新增 CSS 仅作用于 ≤760px，保留已有字号调整。[responsive.css:791](/E:/大模型/OCR/ocr-app/web/responsive.css:791)。
- **测试**：已接入两种手机尺寸、四个视图、切换与底栏断言、截图及桌面恢复检查；完整前端验证 50 项通过，含行长检查。[e2e-mobile.cjs:20](/E:/大模型/OCR/ocr-app/web/tests/e2e-mobile.cjs:20)。

裁决：复用现有 CDP 驱动与表格逻辑；底栏采用 sticky 并保留占位；切换条默认隐藏，由手机媒体规则显示。详见[进度记录](/E:/大模型/OCR/ocr-app/qa/dispatch/T9-mobile.progress.md:1)。

未验证项：浏览器预跑在 `Page.enable` 超时，手机截图、实际溢出及桌面截图断言尚未验证。需 Claude 在沙箱外运行 `node web/tests/e2e-prototype.cjs`。