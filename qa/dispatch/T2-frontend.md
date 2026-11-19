# 派发 T2：前端按交互原型重做

仓库：`e:\大模型\OCR\ocr-app`，分支 `feat/prototype-system`（已切好，不要切换分支、不要提交）。先读 `AGENTS.md`、`docs/plans/2026-11-18-prototype-system.md`（尤其「范围决定」表）、`docs/CONTRACT-v2.md` 全文（以修订 8 为准），再通读原型 `design/prototype/`（index.html、app.js、core.js、style.css、pdf-preview.js）。

后端由另一个执行者同时按修订 8 改造。你按契约写前端，不要等后端，也不要改后端。

## 目标

把 `web/` 换成以原型为外观和交互基准、接真实接口的正式前端。原型的布局、配色、字号、控件位置、文案风格照搬；原型里的模拟逻辑全部换成接口调用。

### 视图

1. **登录**：启动先 `GET /auth/me`。401 显示登录页，风格与原型一致（浅色、居中卡片、品牌「银行文档识别」）。`must_change_password` 时强制改密，密码规则取 `/auth/me` 的 `settings.limits`。会话过期弹登录框，重新登录后重试原请求，不丢未保存的编辑（`web/api.js` 已有 reauthenticate 钩子，可复用）。
2. **顶栏**：品牌 + 导航（首页、工作台、历史记录；管理员多一个设置）+ 右侧用户菜单（显示姓名与角色，菜单项：修改密码、退出）。去掉原型的「交互原型」标签、演示横幅和「参考与设计说明」页。
3. **首页**：上传卡片，限制文字取 `/auth/me`（如「单文件 ≤ 30 MB，PDF ≤ 30 页」）；模型标识写死「PaddleOCR-VL-1.6 行内模型」；提示改为「文件上传至行内服务器识别，原件保留 N 天」。示例卡片五张，打开后在工作台本地演示（沿用原型样张数据与模拟识别），标明「示例，不保存」，不调任何材料接口。四步流程条保留。
4. **上传**：校验扩展名、空文件、`max_file_bytes`；PDF 用 pdf.js 打开，加密 PDF 提示「PDF 已加密，请先解除密码保护」，超过 `max_pages` 拒绝。`POST /documents`（category：PDF 填「PDF 文档」，图片填「图片」）后，逐页渲染成图（PDF 长边 `pdf_long_edge`，图片缩到 `image_long_edge`，单页不超 `max_image_bytes`），并发 2 上传 `PUT .../image`。可复用 `web/media.js` 的渲染与压缩。上传中在列表行和工作台显示进度；失败页可重传。多文件一次选择逐个处理，汇总提示。
5. **工作台**：
   - 左栏：「最近上传」=`GET /documents?mine=1`，「我的收藏」=`favorite=1`；搜索（名称，防抖 300 ms）；筛选下拉层（排序、文件类型、识别状态），用自写的下拉层实现，不用 `popover` 属性；分页「加载更多」（page_size 50）。本次打开过的示例排在最近上传最上面，带「示例」标记。行内显示时间、页数、状态。
   - 标题区：名称、元信息（类别 · N 页 · 上传时间；管理员看他人材料时加「经办：姓名」）、识别状态、核对状态、收藏按钮（`PUT .../favorite`）。
   - 状态名称统一用：待识别、识别中、需处理、识别完成（材料级）；页状态沿用原型 `statusNames`，另加 `cancelled`：已取消。
   - 异常横幅：有 empty/truncated/failed/cancelled 页时显示。
   - 原件栏：`image_url` 显示页图；缩放 60%–200%、步长 10%、适合宽度；缩略页签带页状态；上一页、下一页；原件已清理显示「原件已按保留期清理」。
   - 文本栏：文档解析与 JSON 两个页签；字号 16/18/22，存 localStorage；重新识别按钮调 `POST .../recognize {scope:'all'}`，`MANUAL_EDIT` 时提示原型同款文案；复制（解析页签复制整份全文含页状态，JSON 页签复制 JSON；剪贴板不可用时弹出一个文本框选中整份内容并提示 Ctrl+C）；下载（解析页签导出 TXT，JSON 页签导出 JSON，生成后调 `POST .../export` 登记）。导出内容格式参照原型的 `combinedText` 与 `resultJSON`，来源字段写「PaddleOCR-VL-1.6 识别结果」，JSON 增加 `document_id`、`exported_at`、`review_status`。
   - 编辑本页：停止输入 800 ms 后 `PUT .../pages/{n}/text {version,text}`；保存状态显示「保存中 / 已保存 / 保存失败（点击重试）/ 内容已被修改（载入最新）」；切页、切材料、离开页面前先把未保存内容存掉。模型原文切换显示 `model_text`。恢复本页用原型对话框，确认后 `POST .../restore`。
   - 底栏：核对提示语；「重试异常页」调 `recognize {scope:'abnormal'}`；「确认整份核对」：有 failed/cancelled/未完成页或任一页文本为空时禁用；有 empty/truncated 页时先弹窗列出页码，确认后以 `acknowledged_warnings=true` 提交，否则直接提交 false。
   - 只读：`editable=false` 时隐藏编辑、恢复、重新识别、重试、确认，显示「只读」说明。
   - 轮询：当前材料有 waiting/queued/recognizing 页时每 2 秒 `GET /documents/{id}`；列表有识别中材料时每 5 秒刷新。轮询结果合并时不得覆盖正在编辑的页（按页 `version` 与本地脏标记判断）。
6. **历史记录**：表格列：材料名称、经办（仅管理员）、类别、页数、识别状态、核对状态、上传时间、操作「打开」（进工作台）。筛选：名称、核对状态（默认「已核对」，可选全部、待核对）、识别状态、起止日期；分页。管理员可按经办筛选（下拉，数据来自 `/admin/users`）。
7. **设置（仅管理员）**：四个页签。
   - 运行参数：按 `GET /admin/settings` 的 items 按 group 分组生成表单，显示范围提示与单位；字节类显示为 MB；`api_key` 只写（显示「已配置 / 未配置」）；`source=env` 只读；每项可「恢复默认」；前端校验文案「{label}应为 {min} 至 {max} 的整数」，错误显示在表单内（不要被浏览器原生校验拦截，表单加 `novalidate`）；保存 `PUT /admin/settings`，后端 400 时按 `error.details.key` 标出该项；「测试连接」调 `test-model`。
   - 账号管理、审计日志、运行状态：功能对齐现有 `web/admin.js`（建号后临时密码只显示一次、改姓名角色停用、重置密码、审计筛选分页与 CSV 导出、`/admin/stats` 指标），外观换成原型风格。可移植 admin.js 的逻辑。

### 实现约束

- classic script，无构建，Chrome/Edge 80+；只用 `web/vendor/` 已有库（pdf.js 3.11.174 legacy）。不用 `popover`、`:has()`、CSS 嵌套等 80 不支持的特性。
- 用户数据一律 `textContent`，不用 `innerHTML` 拼用户数据。
- `index.html` 不放 meta CSP（后端响应头已有 CSP，不允许内联脚本与事件属性）。
- 纯逻辑放 `web/core.js`（可在 Node 中 `require`）：材料状态汇总、能否确认与需提示的页、文件校验（参数化限制）、导出文本与 JSON 生成、阅读视图分块、设置校验、列表查询参数拼装。界面与接口调用放其他文件，按职责拆分，单文件不超过约 800 行。
- 旧 v2 前端文件（`r5.js`、`fields.js`、`presentation.js`、`results.js`、`sync.js`、`history.js`、`workbench.js`、`v2*.js`、`v2*.css`、`auth.*`、`admin.js` 等）：能复用的移植进新结构，不再使用的删除；`index.html` 不得加载无用文件。对应的旧测试一并删除或改写。

## 完成定义

- `node web/tests/verify.cjs` 通过：对所有 `web/*.js` 做语法检查，并运行全部单元测试（新写 `web/tests/core.test.cjs` 覆盖 core.js 每个导出函数的正反例）。
- 新写浏览器走查 `web/tests/e2e-prototype.cjs`：用本机 Edge 无头模式（参考旧 `web/tests/e2e-helpers.cjs` 或 `C:/Users/Hebb/AppData/Local/Temp/claude/7fa434109e1c17f6/87eaab86-c503-43bb-a6af-10067c02ed2e/scratchpad/brd11/shots.cjs` 的 CDP 写法），自行用临时数据目录以模拟模式起后端（`python server/app.py --mock`，可参考 `web/tests/e2e-server.py` 建管理员与经办账号），逐项断言：登录与强制改密、上传 PNG 和 `web/tests/fixtures/three-pages.pdf` 并等识别完成、编辑自动保存后刷新仍在、恢复原文、有人工修改时重新识别被拒、文件名含 `blank` 或 `long` 的图片产生空结果或截断页并走确认弹窗、文件名含 `fail` 的失败页重试、导出 TXT 与 JSON、收藏与「我的收藏」、筛选、历史查询与打开、管理员设置校验错误显示、经办看不到设置、控制台无 JS 报错。在 1536×900 和 1366×768 下截图存 `web/tests/screenshots/proto/`。
- 后端修订 8 未完成前，依赖新接口的走查项允许失败，但脚本要写好；回话里列出哪些项因后端未就绪而未验证。
- 沙箱内起不了浏览器就不跑，回话说明，由 Claude 在沙箱外运行。

## 产出与回话格式

- 每完成 3 步写一次 `qa/dispatch/T2-frontend.progress.md`。
- 自己做的取舍写成「裁决：决定；理由；错了代价」，记在 progress 文件里。
- 最后回话只写：结论、新增与删除文件清单、各文件职责一句话、走查覆盖项、未验证项、裁决列表、发现的契约问题。不要贴源码。

## 文件归属

- 可改：`web/**`（`web/vendor/` 只读）、`qa/dispatch/T2-frontend.progress.md`。
- 禁碰：`server/**`、`docs/**`、`AGENTS.md`、`README.md`、`design/**`、`dist/**`、`data/**`、`config*.json`。契约有错或缺口写进回话，不要自行改契约或后端。

## 边界

- 不调用任何真实模型地址。不做 git 提交。
