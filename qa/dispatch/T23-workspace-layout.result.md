已实施布局调整和原件连续滚动，保留 T19–T22 改动，未改后端、未提交或推送。

- `node web/tests/verify.cjs`：81 项测试全部通过。
- 原有 id 均保留；新增 `page-input`、`page-total`。
- 浏览器初始化报 `CDP timeout: Page.enable`，实际布局及截图待 Claude 在沙箱外验证。
- portable 验证因缺少项目配置未通过。

改动位置、id 表、测试结果及接续事项已写入[交接结果](E:/大模型/OCR/ocr-app/qa/dispatch/T23-workspace-layout.result.md)。