结论：后端改造完成，完整后端测试 **166 个全部通过**，其中新增修订 8 测试 14 个。未提交代码。通用验证工具因缺少配置未通过，详情已记录。

改动文件清单（行号范围）：

- [server/api.py](E:/大模型/OCR/ocr-app/server/api.py:11)：11–398
- [server/documents.py](E:/大模型/OCR/ocr-app/server/documents.py:10)：10–124
- [server/db.py](E:/大模型/OCR/ocr-app/server/db.py:62)：62–84
- [server/queue_worker.py](E:/大模型/OCR/ocr-app/server/queue_worker.py:66)：66–67、209–210
- [server/manage.py](E:/大模型/OCR/ocr-app/server/manage.py:294)：294
- [server/config.py](E:/大模型/OCR/ocr-app/server/config.py:13)：13
- [server/runtime_settings.py](E:/大模型/OCR/ocr-app/server/runtime_settings.py:40)：40–41
- [config.example.json](E:/大模型/OCR/ocr-app/config.example.json:12)：12–13
- [test_revision8.py](E:/大模型/OCR/ocr-app/server/tests/test_revision8.py:1)：1–285
- [test_fix2_api.py](E:/大模型/OCR/ocr-app/server/tests/test_fix2_api.py:74)：74
- [test_runtime_settings.py](E:/大模型/OCR/ocr-app/server/tests/test_runtime_settings.py:40)：40
- [test_v2.py](E:/大模型/OCR/ocr-app/server/tests/test_v2.py:252)：252、471
- [T1-backend.progress.md](E:/大模型/OCR/ocr-app/qa/dispatch/T1-backend.progress.md:1)：1–37

裁决列表：

- 保留旧 SCHEMA，收藏单独迁移；便于直接验证旧库升级；后续需维护迁移顺序。
- 同步解除队列的 open 限制、支持恢复 v2 备份；保证新行为可用；遗漏会导致任务不执行或备份无法恢复。
- 未上传原件的目标页返回 400，整体不变；避免无图入队；前端需先完成上传。
- abnormal 请求遇到非目标页正在识别也返回 BUSY_DOCUMENT；按材料级繁忙判断；需等待其他页完成。

发现的契约问题：未规定整份重新识别包含“尚未上传原件”目标页时的响应。当前返回 **400 BAD_REQUEST**，材料、页、审计与队列均不变。