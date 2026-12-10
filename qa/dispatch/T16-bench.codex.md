T16 脚本已实现，交接材料见 [T16-bench.result.md](/E:/大模型/OCR/ocr-app/qa/dispatch/T16-bench.result.md)，含文件行号、裁决和完整运行命令。

- 15 项测试中 14 项通过；图片三种尺寸共 18 次预处理通过。
- PDF 测试及全文件 dry-run 因缺少 PyMuPDF 未通过，待 Claude 复验。
- 未调用真实模型、未切分支、未提交。