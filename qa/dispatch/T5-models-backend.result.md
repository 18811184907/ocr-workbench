结论：T5 后端实现完成，完整验证 **183 项测试通过**，其中新增模型配置测试 18 项；Python 3.8 语法检查通过。未切分支、未提交、未调用真实模型。

改动文件及行号范围：

- `server/model_profiles.py:1–221`
- `server/db.py:74–97`
- `server/runtime_settings.py:27–31、116–126`
- `server/ocr_client.py:65–169`
- `server/model_probe.py:1–80`
- `server/admin_api.py:14–174`
- `server/api.py:30–117`
- `server/documents.py:65–73`
- `server/queue_worker.py:105–124、202–227`
- `server/manage.py:294、355–363`
- `server/tests/test_models.py:1–436`
- `server/tests/test_revision8.py:31–65`
- `server/tests/test_runtime_settings.py:64–306`
- `server/.codex/portable-checks.json:1–3`
- `qa/dispatch/T5-models-backend.progress.md:1–35`

裁决：默认模型校验统一按修订 9；请求头忽略大小写合并；CLI 模拟自检保留跳过连通性，管理测试接口始终真实调用。

发现的契约问题：修订 9 未明确 CLI 模拟自检是否也应真实探测，已记录上述处理，无阻塞问题。