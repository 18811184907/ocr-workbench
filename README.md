# OCR 识别工作台

上传图片或 PDF，逐页调用行内 PaddleOCR-VL-1.6 识别全文，对照原件核对、修改后复制或导出 TXT。

## 使用

1. 复制 `config.example.json` 为 `config.json`，确认 `api_url`；如接口需要密钥，填 `api_key`，或设置环境变量 `OCR_API_KEY`。
2. 双击 `start.cmd`，浏览器自动打开 `http://127.0.0.1:8765/`。关闭命令行窗口即停止服务。
3. 未连接模型时，双击 `start-mock.cmd` 体验模拟模式。模拟结果明确标注「非模型输出」。

页面操作：导入、拖拽或 Ctrl+V 粘贴截图 → 自动逐页识别 → 左看原件、右改文本 → 确认核对 → 复制全文或导出 TXT。快捷键：Ctrl+Enter 确认核对，Alt+←/→ 翻页，Ctrl+Shift+C 复制全文。

## 识别规则

- PDF 在浏览器中逐页转为图片后逐页识别；每页单独显示状态。
- 输出达到长度上限的页标为「可能截断」，空文本页标为「空结果」，失败页显示原因并可单独重试。上述情况下材料显示「部分完成」，须勾选「我已人工补全」才能确认核对。
- 识别状态与核对状态分开记录；已核对文本再修改会回到「未核对」。
- 材料和文本只保存在页面内存中，刷新或关闭页面即丢失；有未导出内容时离开页面会提示。

## 配置

见 `docs/CONTRACT.md`「配置」一节。常用项：`max_tokens`（默认 4096，单页输出上限）、`timeout_seconds`（默认 180）、`max_concurrency`（默认 2）。服务默认只监听本机 127.0.0.1；如需他人访问，用 `--host 0.0.0.0` 启动，并自行评估访问控制，目前没有登录功能。

日志写在 `logs/ocr-server.log`，只记录文件名、页码、大小、耗时和结果码，不记录识别文本与密钥。

## 打包离线便携版

运行 `powershell -ExecutionPolicy Bypass -File build-portable.ps1`，从上级目录的 `OCR-Windows-Portable.zip` 取 Python 3.8 运行时，生成 `dist/OCR-Workbench-Portable.zip`。目标机器解压后双击 `start.cmd` 即可，无需安装 Python。

## 开发验证

```text
python -m unittest discover -s server/tests      # 后端 29 项
node web/tests/verify.cjs                        # 前端单元测试与静态检查
node web/tests/e2e-walkthrough.cjs               # 无头 Edge 走查（模拟后端），截图在 web/tests/screenshots
```

## 尚未完成

- 未用真实模型地址联调；PDF 页图分辨率、`max_tokens` 是否够用、表格输出格式需用脱敏样本验证。
- 未实现登录、权限、历史任务保存和操作审计（需求说明书第六节待确认事项）。
