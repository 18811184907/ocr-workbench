# 任务：OCR 识别工作台前端（frontend）

工作目录 `e:\大模型\OCR\ocr-app`。先读 `docs/CONTRACT.md`（接口契约，必须严格遵守，不得修改）、`../银行OCR通用识别工具需求说明书_初稿.md`（F01–F11、多页规则、验收 A01–A06）。旧原型在 `../ocr-demo/`，可参考其版式与视觉风格（`style.css`、`index.html`），但它用的是假数据，不要沿用示例文本冒充识别结果。

## 目标

重写一个真正可用的单页工作台：导入图片/PDF → 浏览器内逐页转图片 → 调后端 `/api/ocr/page` 逐页识别 → 原件与文本并排核对、修改 → 确认核对 → 复制/导出 TXT。界面文案全部中文。

## 产出文件（只能写这些）

- `web/index.html`、`web/style.css`
- `web/core.js`：纯逻辑，浏览器挂 `window.OCRCore`，Node 下 `module.exports`。不碰 DOM。
- `web/app.js`：界面与流程；可再拆 `web/*.js`（如 `pdf.js` 渲染封装、`api.js`），全部 classic script。
- `web/tests/*.test.cjs`（`node --test`）与 `web/tests/verify.cjs`（跑测试 + `node --check` 每个 js + 检查 index.html 中引用的 id 都存在 + 检查不引用外网 URL）。

禁碰：`web/vendor/`（只读，已放 pdf.js）、`server/`、`docs/`、`.dispatch/` 下的说明文件、上一级目录。

## 功能要求

1. **导入**：按钮、拖拽、粘贴截图（Ctrl+V）。接受 png/jpg/jpeg/webp/pdf，扩展名和文件头都校验；空文件、超过 `limits.max_file_bytes`、PDF 加密或损坏、页数超过 `limits.max_pages` 给出逐文件提示，不影响其他文件。limits 从 `/api/health` 读取。
2. **转图**：图片超过 2560px 长边时等比缩小，导出 JPEG 0.92（PNG 小图保留 PNG）；EXIF 方向由浏览器 `createImageBitmap(file, {imageOrientation:'from-image'})` 处理，失败回退 `<img>`。PDF 用 pdf.js（`pdfjsLib.GlobalWorkerOptions.workerSrc = 'vendor/pdfjs/pdf.worker.min.js'`）按长边约 2000px 渲染，单页超过 max_image_bytes 时降低质量/尺寸重试。
3. **队列**：多份材料排队，前端同时最多 2 个页面请求在途。材料状态：待识别、排队中、识别中（显示 已完成页/总页）、完成、部分完成（有失败、截断或空结果页）、失败、已取消。页状态：待识别、识别中、完成、空结果、可能截断、失败（附错误 message）。retryable 错误自动重试 1 次（间隔 2 秒），之后由用户点「重试失败页」。可取消某份材料的剩余页。
4. **核对界面**：左侧材料列表（名称、页数、识别状态徽章、核对状态徽章、搜索）；中间原件预览（页码切换、缩放 50%–300%、适合宽度、旋转 90°，旋转后可「按此方向重新识别本页」）；右侧文本编辑区编辑当前页文本，顶部显示本页状态与提示（截断/空结果/失败原因），可切换「本页 / 全文」视图（全文视图只读，按页序拼接，页间用 `—— 第 N 页 ——` 分隔）。页码缩略条中失败页、截断页醒目标出，点击跳转。
5. **核对状态**与识别状态分开：未核对 / 已核对。存在失败页或未识别页时「确认核对」不可用并说明原因；截断页或空结果页需勾选「我已人工补全」才能确认。已核对后再改任一页文本自动回到未核对。
6. **恢复识别文本**：恢复当前页为模型原始文本，先确认提示。
7. **复制与导出**：复制全文；导出 UTF-8 BOM 的 TXT，文件头写材料名、导出时间、识别来源（模型名或「模拟模式」）、核对状态、各页状态汇总；未核对时导出前弹确认。可选「导出全部已核对材料」打包为多个 TXT 依次下载即可（不引入 zip 库）。
8. **离开提醒**：存在识别中任务、未导出的修改或未导出的结果时，`beforeunload` 提示。
9. **顶部状态**：从 `/api/health` 显示 已连接模型 / 模拟模式 / 未配置 / 后端不可达，并给出处理提示（例如双击 start-mock.cmd 体验模拟模式）；每 30 秒重新探测一次。模拟模式时整页显示醒目横幅。
10. **快捷键**：Ctrl+Enter 确认核对，Alt+←/→ 翻页，Ctrl+Shift+C 复制全文。
11. 数据只在页面内存中，刷新即丢失，界面说明此点。用 `URL.createObjectURL` 的要在删除材料时 revoke。可删除材料（识别中先取消）。

## core.js 至少导出并测试

`validateFile({name,size,type}, limits)`、`sniffType(uint8Array)`、`docRecognitionStatus(pages)`、`canConfirm(doc)`（返回 {ok, reason}）、`applyEdit(doc, pageIndex, text)`（返回新对象，已核对改动后回未核对）、`buildFullText(doc)`、`buildExport(doc, {model, mode, now})`、`scaleToFit(w, h, maxSide)`、`shouldAutoRetry(error, attempt)`。不可变更新，不就地修改入参。

## 完成定义

1. `node web/tests/verify.cjs` 通过，core.js 每个导出函数都有测试，含边界：空文本、全部失败、部分截断、确认后修改、大小写扩展名、伪装扩展名（.png 实为 PDF 头）。
2. 用无头浏览器做一次走查（若本机可用 Playwright/Chrome；不可用就写好只读走查脚本 `web/tests/e2e-walkthrough.cjs`，说明需在沙箱外由 Claude 运行）：先 `python server/app.py --mock --port 8799` 起后端（后端由另一位执行者同时编写，若 `server/app.py` 尚不存在，就在测试里用 Node 写一个符合契约的临时假后端，放在 `web/tests/fake-server.cjs`），导入一张 png 和一个 3 页 PDF（测试素材可用 canvas/pdf 生成后放 `web/tests/fixtures/`），验证逐页识别、失败页重试、编辑后核对状态变化、导出内容。
3. 页面在 1366×768 与 1920×1080 下不出现横向滚动条，元素不重叠；截图保存到 `web/tests/screenshots/` 并在回话里列出路径。
4. 不引用外网资源，不使用 `innerHTML` 拼接用户数据（文件名、识别文本一律 textContent）。

## 边界与回话

- 不联网安装依赖（Playwright 若本机全局已装可用）。
- 每完成 3 步写 `.dispatch/frontend.progress.md`。自定取舍写「裁决：决定；理由；错了代价」。
- 最终回话只写：结论、文件清单（文件:行号指向关键函数）、测试与走查命令及结果、截图路径、裁决列表、遗留问题。不贴源码。
