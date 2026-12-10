# T31 进度

- 第一轮（2026-12-02）超时中断：已有 server/pdf_render.py、server/pdf_split.py、schema 8 迁移（documents 加 split_status、split_done、pdf_path、split_error）、app.py 插入 lib/、runtime_settings 加 pdf_split_concurrency。原进度文件中文丢失，已由 Claude 重写；db.py 缩进错误已由 Claude 修复。
- 第二轮 T31a 因网络反复重连未改代码，使用者叫停后改由 Claude 自做（2026-12-01）：
  - 后端：pdf_render/pdf_split 重写（子进程拆页、ASCII stdout、原子写页）；新增 pdf_jobs.py（流式收 PDF、数页校验、按 split_done 续拆、取消/超时/崩溃处理、并发上限）；documents/api/app/api_v1/admin_api 接入；新增 server/tests/test_server_pdf.py 11 项。
  - 前端：api.uploadPdf（XHR 进度）、upload.sendPdf、工作台「服务器拆页 x/N」与轮询、运行状态卡片、设置与审计中文名。
  - 打包：package.py --with-wheels（校验 cp312/py3 与架构、路径越界、解压到 lib/ 并入清单）；build-portable.ps1 解压 ../runtime-wheels/win32-cp38；.gitignore 加 /lib/；deploy 测试新增 2 项。
  - 文档：CONTRACT-v2 修订 20、API-v1 PDF 提交、README 部署说明；qa/api/example_client.py 支持 .pdf。
