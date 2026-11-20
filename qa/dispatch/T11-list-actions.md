# 派发 T11：工作台材料列表行内「收藏」「删除」小图标

仓库 `e:\大模型\OCR\ocr-app`，分支 `feat/prototype-system`，不要切分支、不要提交。先读 `AGENTS.md`。上一提交 f6dec47 已含移动端与缩放改动，保持不变。

## 目标

### A. 列表行右下角两个小图标
参照使用者给的样式：每条材料行右下角（时间/页数/状态那一行的右端）放两个线条小图标按钮：收藏（☆，已收藏为实心 ★ 并用主色）和删除（垃圾桶）。
- 显示规则：桌面端在行悬停、键盘聚焦或该行为当前打开材料时显示，其余时候隐藏（`opacity:0`，仍占位，避免悬停时文字跳动）；已收藏的 ★ 始终显示。手机端（≤760px）始终显示。
- 图标尺寸约 16px，点击区不小于 28×28（手机 36×36），`aria-label` 写「收藏」/「取消收藏」/「删除」，`title` 同。图标用文本字符或内联 SVG（用 DOM API 创建，不用 innerHTML 拼用户数据）；不引外部图标库。
- 行结构：现在整行是 `<button class="doc-row">`，按钮里不能再嵌按钮。改为外层 `div.doc-row`（保留 active 等类名与现有样式观感），内部一个占满的打开按钮 + 一个操作区；或其他合法结构。保持键盘可达、点图标不触发打开。现有 e2e 里依赖 `#document-list button b` 选择器的地方相应更新（打开按钮内仍保留 `b` 名称节点最省事）。
- 收藏：调用现有 `PUT /documents/{id}/favorite`（复用 `favorite-current` 的逻辑，抽成一个函数两处共用），成功后刷新该行与标题区收藏按钮状态；在「我的收藏」列表里取消收藏后该行移除。示例材料只改本地状态。
- 删除：先弹确认对话框（新增一个 `<dialog id="delete-dialog">`，样式同现有 `reset-dialog`）：标题「删除材料」，正文「删除后「{名称}」将从列表和历史记录中移除，原件 7 天后清理。确定删除？」（名称用 textContent 填入）。确认后调用 `api.deleteDocument(id)`（已存在，`DELETE /documents/{id}`），成功 toast「已删除」并刷新列表；若删除的是当前打开的材料，先保存未保存的编辑再删除，删除后清空工作台回到空状态。示例材料删除即从本次列表移除，不调接口。只读材料（`editable=false`，如管理员看他人材料）不显示删除图标；列表本就是 `mine=1`，正常都是本人材料。
- 失败按现有 `ui.guard` 方式提示。

### B. 原件缩略页签状态字被截断
使用者截图：桌面工作台左侧缩略页签里「识别完成」右侧被截，页签栏底部出现横向滚动条（推测浏览器设置了最小字号，8px 被放大到 12px）。要求：页签栏不出现横向滚动条（`overflow-x: hidden`）；状态字在页签内居中，放不下时允许换成两行（不截字、不溢出），或缩短为两字状态（「完成」「失败」等）——二选一，记裁决。桌面外观在正常字号下不变。

## 完成定义

- `node web/tests/verify.cjs` 通过；`web/tests/workspace.test.cjs` 补单元测试：行渲染含两个图标按钮、点击图标不触发打开、已收藏态、示例材料删除不调接口。
- e2e（`e2e-prototype.cjs` 内）补断言：桌面悬停一行后图标可见；点收藏后「我的收藏」出现该材料、再点取消后消失；删除一份材料（专门上传一份用于删除的 PNG）经确认后从列表和 `GET /documents?mine=1` 消失；手机 390 宽下图标可见且无横向溢出。截图 `workspace-list-actions-1536x900.png`。
- 沙箱里起不了浏览器就不跑，回话说明，由 Claude 在沙箱外运行。
- 把 `web/index.html` 中所有 `?v=20261119c` 改为 `?v=20261119d`。

## 产出与回话格式

- 每完成 3 步写 `qa/dispatch/T11-list-actions.progress.md`；自定取舍记「裁决：决定；理由；错了代价」。
- 回话只写：每条目标的处理结论与文件:行号、裁决、未验证项。不贴源码。

## 文件归属

- 可改：`web/workspace.js`、`web/workspace.css`、`web/responsive.css`（不动顶部 zoom 规则）、`web/index.html`（加 delete-dialog、改版本号）、`web/ui.js`（如需通用确认对话框）、`web/tests/**`、`qa/dispatch/T11-list-actions.progress.md`。
- 禁碰：`web/vendor/**`、`server/**`、`docs/**`、`AGENTS.md`、`README.md`、`design/**`、`dist/**`、`config*.json`、`web/management*.{js,css}`。

## 边界

- 不调用任何真实模型地址；不做 git 提交；不改后端接口。
