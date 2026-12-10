- A：已实现时间预设、自定义日期及清空逻辑，仍使用 `from/to`。[core.js:500](/E:/大模型/OCR/ocr-app/web/core.js:500)、[management.js:50](/E:/大模型/OCR/ocr-app/web/management.js:50)。
- B：已调整手机表单字号、间距、日期框边界及查询按钮；已更新 viewport 和版本号。[management.css:584](/E:/大模型/OCR/ocr-app/web/management.css:584)、[index.html:5](/E:/大模型/OCR/ocr-app/web/index.html:5)。
- C：已实现手机默认折叠、条件计数，名称框沿用表单回车查询；桌面始终展开。[management.js:29](/E:/大模型/OCR/ocr-app/web/management.js:29)、[management.css:545](/E:/大模型/OCR/ocr-app/web/management.css:545)。
- 验证：完整前端验证通过，53 项测试通过；进度与裁决见 [进度记录:25](/E:/大模型/OCR/ocr-app/qa/dispatch/T10-history-filter.progress.md:25)。

裁决：自定义日期值由界面收集，纯函数对 `custom` 返回 `{}`；保留起止标签，避免依赖 iOS 空值提示。

未验证：浏览器连接报 `CDP timeout: Page.enable`，断言和两张本轮截图未完成。需 Claude 在隔离环境外运行浏览器检查，并确认 iPhone 微信表现。[e2e-history.cjs:5](/E:/大模型/OCR/ocr-app/web/tests/e2e-history.cjs:5)。