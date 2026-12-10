# T31 服务器拆分 PDF：pypdfium2 渲染、Pillow 存 JPEG

工作目录 `e:/大模型/OCR/ocr-app`。先读 AGENTS.md、`docs/CONTRACT-v2.md`（至修订 19）、`docs/API-v1.md`。基线是提交 `559fc73`。未跟踪的 `docs/figures/` 别碰。

不要向任何人提问；遇到取舍按下面要求自行决定，并记「裁决」行。

## 背景与目标

现在 PDF 在浏览器里用 pdf.js 逐页拆成图片再逐页上传。几百页的合同拆分慢、吃浏览器内存，拆到一半关网页就断。改为：浏览器把整份 PDF 上传，服务器用 pypdfium2 渲染每页、用 Pillow 存 JPEG，边拆边入队识别。上传完成后经办人可以关网页。对外接口 `/api/v1/jobs` 同时支持提交 PDF。

使用者已拍板引入这两个二进制依赖，打破「后端只用标准库」的约束，**仅限这两个包**，版本固定：`pypdfium2==4.30.1`、`Pillow==10.4.0`（Python 3.8 能用的最后一版）。其余代码仍只用标准库、兼容 3.8。

## 要做的

### 1. 依赖装载（可选依赖，缺了要能降级）

- 依赖放在应用根目录 `lib/`（加入 `.gitignore`，不入库）。`server` 启动时若 `lib/` 存在就插到 `sys.path` 最前。开发机上也可以直接用已安装的包（本机 Python 3.12 已装 pypdfium2 4.30.1 与 Pillow 10.4.0）。
- 新建 `server/pdf_render.py`：延迟导入 pypdfium2 与 PIL，导入失败时 `available() == False`，记一条启动日志，不影响其他功能。
- 设置接口返回给前端的数据里加 `capabilities.server_pdf`（布尔）。为 false 时前端保持现有 pdf.js 路径，行为完全不变。运行状态页显示「服务器拆分 PDF：可用 / 不可用（缺少依赖）」及两个包的版本。

### 2. 拆页在子进程里做

PDFium 解析不可信文件，崩溃或卡死不能拖垮主服务。

- 新建 `server/pdf_split.py`，可 `python -m server.pdf_split` 运行：参数为 PDF 路径、输出目录、长边像素、单页字节上限、起始页（用于续拆）。逐页渲染：白底，按 `pdf_long_edge` 缩放，RGB，JPEG 质量从 85 起，超过 `max_image_bytes` 时逐步降质量（不低于 50），仍超限则缩小尺寸。每页写成 `<page_no>.jpg`，先写临时名再改名，保证主进程看到的都是完整文件。最后写一个结果文件（成功，或错误码加说明）。
- 主进程用 `subprocess` 启动，所用 Python 为 `sys.executable`。总超时为 60 秒加每页 10 秒。超时、异常退出都按失败处理。
- 同时拆分的文件数为新的管理员设置 `pdf_split_concurrency`（默认 1，范围 1–4，在管理页即时生效）。超出的排队等待。

### 3. 网页上传流程

- 建材料沿用 `POST /api/documents`，新增 `server_split: true`。此时不要求 `page_count`，材料进入新状态「拆分中」（名称自定，契约里写清楚）。
- 新增 `POST /api/documents/{id}/pdf`：请求体为 PDF 原始字节，`Content-Type: application/pdf`。
  - **分块流式写盘**，不整份读进内存。超过 `max_file_bytes` 立即 413。文件头不是 `%PDF-` 返回 400。
  - 写完后用 pypdfium2 取页数（可以在子进程里做，也可以在主进程里只打开取页数，自行裁决），然后检查页数上限和每人每日页数，不通过返回 413 或 429 并删除文件。加密 PDF 返回 400 `PDF_ENCRYPTED`，损坏返回 400 `PDF_INVALID`。
  - 通过后写入 page_count，响应立即返回，后台排队拆分。
- 后台拆分时，每拆出一页就建页面记录、存原图，并按现有规则入队：网页材料走现有入队规则，智能识别时先分类后入队，分类用的页按现有逻辑取。识别不必等整份拆完。
- 拆分进度 `split_done / page_count` 随材料详情和作业台列表返回。前端在作业台显示「服务器拆页 12/300」。
- 取消或删除材料时立即终止它的拆分子进程，已拆出的页按现有取消、删除逻辑处理。
- **重启续拆**：服务重启后，对「拆分中」的材料从已有页之后接着拆。PDF 文件丢失则材料失败并说明原因。
- 拆分全部成功后删除 PDF 原文件。页图就是原件，保留期沿用现有规则。拆分失败时保留已拆出的页，材料标为部分失败，错误信息写清第几页失败。

### 4. 前端

- `capabilities.server_pdf` 为 true 时，上传 PDF 只在浏览器里读页数（用 pdf.js 读页数，这样超页数能在上传前提示；读不出也不阻止上传），然后整份上传，显示上传百分比（XHR upload progress）。上传完成后提示「已上传，服务器正在拆页，可以关闭网页」。
- 上传失败时，现有「重传失败页」按钮改为对这份材料重传整个 PDF。
- 图片上传、pdf.js 降级路径不变。改过的 js/css 在 `web/index.html` 的 `?v=` 升到 `20261201a`。一律 textContent。

### 5. 对外接口

- `POST /api/v1/jobs` 支持请求体为 PDF 原始字节，`Content-Type: application/pdf`，`name`、`external_id`、`category` 走查询串。走同一套流式写盘、校验和后台拆分。每日页数在拿到页数后判断。JSON Base64 方式不支持 PDF，收到时返回 400 并提示改用原始字节。
- job 状态在拆分中时为 `splitting`，在 `queued` 之前。`finished_at` 要等拆分和识别都结束才有值。
- `server_pdf` 不可用时，PDF 提交返回 400 `PDF_NOT_SUPPORTED`。
- 更新 `docs/API-v1.md` 和 `qa/api/example_client.py`，`--image` 接受 .pdf 文件。

### 6. 打包

- `deploy/package.py` 加参数 `--with-wheels DIR`：把目录里的 .whl 解压进包内 `lib/`（wheel 就是 zip，直接解压，不调 pip）。要校验 wheel 的平台标签与 `--arch` 一致，Python 标签与随包 Python 一致，不一致就报错。不给这个参数时照常打包，并打印警告「未带 PDF 依赖，PDF 将由浏览器拆分」。
- `build-portable.ps1` 同样把 `..\runtime-wheels\win32-cp38\*.whl` 解压进 `lib/`，目录不存在就警告并跳过。便携包是 **32 位** Python 3.8.10 嵌入式运行时，用 `python38._pth` 定路径，`lib/` 由 server 启动时插入 sys.path。32 位进程内存约 2 GB，主进程不得持有整页位图。
- 依赖包已经下载好，在仓库外 `e:/大模型/OCR/runtime-wheels/{win32-cp38,linux-x86_64-cp312,linux-aarch64-cp312}/`，每个目录里各有这两个包。不要把 wheel 或 `lib/` 放进仓库。
- 更新 `deploy/test_deploy.py`、README 与部署说明：写明 Linux 要求 glibc 2.17 及以上，以及缺依赖时的降级行为。

### 7. 契约与设置

- `docs/CONTRACT-v2.md` 追加修订 20：新状态、新接口、新错误码、`capabilities`、`pdf_split_concurrency`。
- 如果新状态需要改表，schema 7 → 8，SQLite 与 MySQL 都迁移，MySQL DDL 能容忍重复执行，`server/manage.py` 同步。

## 完成定义

- `python -m unittest discover -s server/tests` 全部通过。测试用的 PDF 在测试里用 pypdfium2 现场生成，或用很小的内嵌字节，不放二进制样本文件。需要 pypdfium2 的测试用 `skipUnless(available())`，但在本机必须实际运行，不能跳过。新增测试至少覆盖：
  - 流式上传与超大小 413；
  - 非 PDF 400、加密 PDF 400、损坏 PDF 400；
  - 超页数 413、超每日页数 429；
  - 逐页拆出并入队，识别不等全部拆完；
  - 单页超过字节上限时降质量；
  - 子进程超时与崩溃按失败处理；
  - 取消时终止子进程；
  - 重启续拆；
  - 拆完删除 PDF；
  - 并发上限；
  - 依赖缺失时 `server_pdf` 为 false，且 PDF 走旧路径；
  - 对外接口提交 PDF、`splitting` 状态、`PDF_NOT_SUPPORTED`；
  - 打包时 wheel 平台标签校验。
- 数据层的改动 SQLite 与 MySQL 都要能过。沙箱里连不上 MySQL 时写明「交 Claude 运行」。
- `node web/tests/verify.cjs` 通过。浏览器 e2e：在 `web/tests/e2e-prototype.cjs` 里加服务器拆分流程（上传多页 PDF → 看到拆页进度 → 识别完成），同时保留 pdf.js 降级流程的覆盖。e2e 固定端口 8801/9251，不要动 8765 的演示服务器。沙箱起不了浏览器时写明交 Claude 运行。
- 实测一次：在测试里或用脚本生成一份 300 页的 PDF，记录服务器拆分总耗时和主进程内存峰值，写进结果。

## 产出与回话

- 每 3 步写 `qa/dispatch/T31-server-pdf.progress.md`。自定的取舍记「裁决：决定；理由；错了代价」。
- 结果写到 `--out` 指定的文件：结论、改动文件:行号、新增接口与字段、测试命令与结果、300 页实测数字、未验证项、改过的旧断言及理由。不贴源码。

## 文件归属

可改：`AGENTS.md`（只改架构约束里第三方包例外那一条，Claude 已先改，保持一致即可）、`server/`（`server/_vendor/` 除外）、`web/*.js`、`web/*.css`、`web/index.html`、`web/tests/`、`docs/CONTRACT-v2.md`、`docs/API-v1.md`、`qa/api/`、`qa/dispatch/T31-*`、`deploy/package.py`、`deploy/test_deploy.py`、`deploy/package-files.txt`、`build-portable.ps1`、`README.md`、`.gitignore`。

禁碰：`server/_vendor/`、`web/vendor/`、`design/`、`config.json`、`.claude/`、`dist/`、`docs/figures/`、`docs/plans/`、`e:/大模型/OCR/runtime-wheels/`（只读）。

## 边界

- 不提交、不推送、不连非本机数据库、不访问外网，不用 pip 安装任何东西。
- 所有文件 UTF-8 写入，不用 PowerShell 重定向写中文。写完自检，确认没有 `???`。
- 不要为了让测试通过而削弱已有断言。
