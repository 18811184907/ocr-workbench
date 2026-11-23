# 派发 T18：截断页自动切片重识别

仓库 `e:\大模型\OCR\ocr-app`，分支 `feat/prototype-system`，不要切分支、不要提交。先读 `AGENTS.md`、`docs/CONTRACT-v2.md`（含修订 11）、`docs/plans/2026-11-22-quality-speed.md`。

## 背景（Claude 实测，2026-11-23）

GLM-4V-Flash 单页输出上限 1024 token。约 1900 字、16 段的页面整页识别时 `finish_reason=length`，漏 13.5%；在中间段落空白处切成上下两段并发识别，每段约 600 token，16 段全对，漏 0.6%，耗时不变。后端只用标准库、解不了 JPEG，所以切图在浏览器里做。

## 目标

1. **后端接口** `POST /documents/{id}/pages/{n}/split`，请求体 `{strips:[dataURL,...], version:int}`：
   - 权限、材料与页存在性校验同 `region`；`strips` 为 2–4 张，每张按 `region` 的图片校验（魔数、类型、`max_image_bytes`）；`version` 与页当前 `version` 不符返回 409 `CONFLICT`。
   - 页状态须为 `truncated`（含 `near_limit`）或 `done`/`empty`，`queued`/`recognizing` 时 409 `BUSY`。
   - 把页状态置为 `recognizing`，用整页队列的并发槽（`max_concurrency`）同时识别各段，每段走与整页相同的 `recognize` + `tidy`；全部成功后按顺序拼接（见第 2 条）。
   - 结果写入：沿用 worker 的写法（`model_text` 写拼接结果；`text` 未被人工改过时同步）。任一段 `finish_reason=length` 或接近上限 → 状态 `truncated`、`finish_reason='near_limit'` 或 `length`；否则 `done`、`finish_reason='split'`。拼接结果为空 → `empty`。任一段失败 → 页恢复为调用前的状态与文本（不得丢失原识别结果），接口返回该错误（固定中文提示）。
   - 记审计 `recognize_split`（detail 只含 strips 数、结果状态）。返回 `{ok, page:PageDetail}`。
   - 路由加入 `route_exists` 白名单；同一页同时只允许一个 split 请求。
2. **拼接规则**（放在 `server/tidy.py` 新函数 `join_strips(texts) -> str`，纯函数）：
   - 段与段之间用一个空行连接。
   - 表格跨段：前一段末尾是 Markdown 表格、后一段开头也是表格且列数相同时：若后一段带分隔行且表头与前一段表头相同，删去后一段的表头与分隔行；若表头不同（模型把数据行当成了表头），保留该行作为数据行、只删分隔行；然后直接接在前一段表格之后，中间不留空行。
   - 拼接后再整体过一次 `tidy`。
3. **前端切片与触发**
   - 纯函数 `OCRCore.splitPoints(rowInk, height, parts)`：输入每行「墨迹像素数」数组，返回 `parts-1` 个切点。在每个目标位置（等分点）上下 15% 范围内找连续空白行（墨迹 ≤ 行宽 0.5%）最长的一段，取其中点；找不到则取该范围内墨迹最少的行。切点须严格递增且每段高度 ≥ 总高 20%。
   - 在 `web/media.js`（或新文件，记得加进 index.html 与 verify 资源检查）实现：加载页原图（现有原图地址，同源）到 canvas，灰度后按「比该页背景亮度中位数暗 60 以上」统计每行墨迹，调用 `splitPoints`，按切点裁成各段，沿用 `encode` 的压缩规则得到 dataURL。
   - 段数：`finish_reason='length'` 切 3 段，`near_limit` 切 2 段。
   - **自动触发**：工作台打开材料并轮询页状态时，发现页状态为 `truncated` 且 `finish_reason` 不是 `split`、本浏览器会话里该页还没自动切过，就自动发起一次切片重识别（同一时间最多 1 页，排队进行）。页卡片上显示「分段重识别中」。
   - **手动入口**：状态为「可能截断」的页，在现有操作区加按钮「分段重新识别」（经办和管理员可见），点击按 2 段执行；再次点击可重复执行。
   - 界面文案中文；用户数据一律 `textContent`。
4. **契约与文档**：`docs/CONTRACT-v2.md` 第 7 节追加「2026-11-23 修订 12」：新接口、`finish_reason` 新值 `split`、拼接规则、前端切点算法与触发规则、审计动作 `recognize_split`（同时补进第 3 节审计动作清单）；并写明「新增模型的默认提示词改为逐字转写版本（`server/model_profiles.py` 的 `DEFAULT_PROMPT`，前端 `DEFAULT_MODEL_PROMPT`），内置默认模型仍为 `OCR:`」——这两处 Claude 已改好，你只写契约。`AGENTS.md`、`README.md` 的「修订 11」改为「修订 12」。
5. **测试**
   - 后端：接口正常路径（模拟识别，2 段与 3 段）、版本冲突 409、状态不符 409、段数越界 400、任一段失败时页恢复原状态与原文本、人工改过的 `text` 不被覆盖、审计记录；`join_strips` 的表格跨段三种情况与普通拼接。
   - 前端：`splitPoints` 单元测试（有空白带、无空白带、切点递增与最小段高）；`node web/tests/verify.cjs` 通过。
   - 浏览器走查：`web/tests/e2e-prototype.cjs` 里补一步——模拟模式下文件名含 `long` 的页会返回 `finish_reason=length`（见 `server/ocr_client.py` 模拟分支），断言该页被自动切片后状态变为「识别完成」且 `finish_reason` 为 `split`。你在沙箱里起不了浏览器就写好用例，在回话里说明，由 Claude 在沙箱外运行。
   - 两种数据库：SQLite 你跑；MySQL 由 Claude 跑。

## 完成定义

- `python -m unittest discover -s server/tests` 全部通过（SQLite）；`node web/tests/verify.cjs` 通过。
- 兼容 Python 3.8；前端 classic script、Chrome/Edge 80+，不引新第三方库。

## 产出与回话格式

- 每 3 步写 `qa/dispatch/T18-split-recognize.progress.md`；自定的取舍记「裁决：决定；理由；错了代价」。
- 回话写到 `qa/dispatch/T18-split-recognize.result.md`：每条目标结论与文件:行号、裁决、测试结果、需 Claude 运行的命令、未验证项。不贴源码。

## 文件归属

- 可改：`server/api.py`、`server/app.py`（仅路由白名单如需）、`server/queue_worker.py`、`server/tidy.py`、`server/documents.py` 或现有页状态相关模块（如需）、`server/tests/**`（新增或修改与本功能相关的测试）、`web/*.js`、`web/index.html`（仅 `?v=` 与新脚本引用）、`web/*.css`（仅新增按钮或状态的少量样式）、`web/tests/**`、`docs/CONTRACT-v2.md`、`AGENTS.md`、`README.md`（仅修订号）、`qa/dispatch/T18-*`。
- 禁碰：`server/db.py`、`server/_vendor/**`、`server/model_profiles.py`、`server/config.py`、`server/runtime_settings.py`、`qa/bench/**`、`dist/**`、`config.json`、`design/**`。

## 边界

- 不调用任何真实模型地址；不连非本机数据库；不做 git 提交；视觉改动只限新增按钮与状态文字，不改整体样式。
