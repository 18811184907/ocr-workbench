**结论**

前端重做已落地，完整验证 **34 项单测通过**；语法、资源、安全静态检查、UTF-8、差异检查及中文检查通过。未切分支、未提交、未改后端、未调用真实模型。

**新增与修改文件、职责**

以下路径均相对仓库根目录。

| 文件 | 职责 |
|---|---|
| `web/session.js` | 登录、强制改密、会话恢复与退出 |
| `web/workspace.js` | 材料列表、逐页对照、核对、导出与轮询 |
| `web/editor.js` | 自动保存、冲突处理、重试与离开前保存 |
| `web/upload.js` | PDF 流式渲染、两页并发上传、进度和失败页重传 |
| `web/ui.js` | 安全节点、弹窗、复制备用方式与下载 |
| `web/samples.js` | 五类原型样张，仅本地演示 |
| `web/management.js`、`management.css` | 历史查询及四个管理员页签 |
| 修改 `web/index.html`、`style.css`、`app.js` | 原型外观、正式入口、路由和模块整合 |
| 修改 `web/core.js`、`api.js` | 纯逻辑及接口封装 |
| 新增测试 `api.test.cjs`、`editor.test.cjs`、`management.test.cjs`、`prototype-ui.test.cjs`、`upload.test.cjs`、`workspace.test.cjs` | 接口、保存、管理、页面、上传与工作台回归 |
| 修改 `web/tests/core.test.cjs`、`verify.cjs` | 核心逻辑测试与完整验证入口 |
| `web/tests/e2e-prototype.cjs`、`e2e-proto-driver.cjs`、`e2e-proto-server.py` | Edge 业务检查、临时模拟服务及截图 |
| [T2-frontend.progress.md](/E:/大模型/OCR/ocr-app/qa/dispatch/T2-frontend.progress.md) | 分批进度、验证证据和裁决 |

**删除文件**

- 旧前端：`admin.js`、`auth.js`、`auth.css`、`fields.js`、`history.js`、`presentation.js`、`r5.js`、`results.js`、`sync.js`、`workbench.js`、`v2.js`、`v2.css`、`v2-views.css`。
- 旧测试：`business*.test.cjs`、`fields.test.cjs`、`presentation.test.cjs`、`queue.test.cjs`、`results.test.cjs`、`settings*`、`r5*`、`v2-*`，以及旧 `e2e-all`、`e2e-fixtures*`、`e2e-helpers`、`e2e-server.py`、`e2e-v2`、`e2e-walkthrough`。
- 已有截图和导出文件改动保留。

**走查覆盖项**

脚本已编写登录强改、角色权限、PNG/PDF、自动保存刷新、恢复原文、人工修改保护、异常页确认、失败重试、TXT/JSON、收藏、筛选、历史打开、设置错误及两种分辨率截图。

**未验证项**

Edge 调试连接建立后，首条 `Page.enable` 超时；业务走查尚未开始，控制台与视觉检查未完成，未生成新截图。需由 Claude 在沙箱外运行 `node web/tests/e2e-prototype.cjs`；新接口联调结果仍待确认。

**裁决列表**

- 状态按本次派发使用“识别”；理由：用户要求优先；错了代价：仅需调整显示文案。
- 复用现有接口、媒体模块及离线库；理由：符合无构建约束；错了代价：自行维护界面状态。
- 保存失败阻止切换，离开页面用 keepalive；理由：保留编辑；错了代价：断网或强制关闭仍可能无法保存。
- 沿用 `web/.codex` 验证配置；理由：遵守文件归属；错了代价：根目录检查由总负责人整合。
- 浏览器检查交回 Claude；理由：当前环境调试命令超时；错了代价：交互与视觉尚待验收。
- 模型地址允许空值按后端字段说明 `min=0` 执行；理由：初始未配置时仍能保存其他参数；错了代价：规则收紧时同步调整。

**发现的契约问题**

1. 修订 8 的状态中文仍为“解析”，与本次派发及计划要求不一致。
2. 模型地址是否允许空值未明确写出，当前后端字段说明允许。