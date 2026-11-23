核心实现已落地，结果见 [T18 交回报告](E:/大模型/OCR/ocr-app/qa/dispatch/T18-split-recognize.result.md)。

- SQLite：237 项，跳过 12 项，通过。
- 前端：69 项全部通过。
- 尚未完成：大于 64 KB 的请求仍返回 413；因超出 `app.py` 修改授权，已备好补丁和回归用例交 Claude。
- 浏览器因 CDP 超时未完成，MySQL 待 Claude 验证。

未切分支、未提交。