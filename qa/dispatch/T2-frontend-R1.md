# 派发 T2-R1：前端返工（第 1 轮）

仓库 `e:\大模型\OCR\ocr-app`，分支 `feat/prototype-system`，不要切分支、不要提交。先读 `AGENTS.md`、`qa/dispatch/T2-frontend.md`（原派发，约束全部仍然有效）、`qa/dispatch/T2-frontend.progress.md`（你上一轮的进度与裁决）。

上一轮单元测试与 `node web/tests/e2e-prototype.cjs` 均已通过（Claude 在沙箱外跑过）。验收发现以下问题，逐条修复。

## 问题清单

1. **打开示例后「最近上传」丢失真实材料（缺陷）**。复现：已有材料的账号登录，首页点任一示例卡片，进入工作台后左栏只剩该示例，服务器上的材料不显示；`GET /api/documents?mine=1` 本身返回正常。要求：示例排在最上方，下面照常列出服务器材料。在 e2e 中加断言覆盖此路径（先上传一份，再回首页开示例，检查两者同时在列表中）。
2. **列表加载期间显示「未找到匹配材料」**。加载中显示「加载中…」，只有接口返回空结果才显示「未找到匹配材料」。空状态文字与列表行左右留白一致（现在贴着左边缘）。
3. **设置页文案与布局**：
   - 字符串类设置项的范围提示写成「最长 N 字」；`api_key` 不显示范围，只显示「已配置 / 未配置」。
   - 每项下方的来源标签写全：「来源：默认值」「来源：界面保存」「来源：配置文件」「来源：环境变量（只读）」。
   - 1366×768 下「恢复默认」按钮文字溢出，按钮不得换行或溢出。
4. **代码格式（可维护性）**：现在照搬了原型的压缩写法（`style.css` 单行 1.6 万字符，`management.js`、`media.js`、`workspace.js`、`index.html` 单行数百到上千字符）。正式系统要交行内维护，改为常规格式：
   - JS 一行一条语句，单行不超过 120 字符，函数之间空行，关键业务规则（确认条件、轮询合并、自动保存冲突）加一两句中文注释。
   - CSS 一条规则一个块、一个声明一行；可按视图拆成多个文件（如 `base.css`、`home.css`、`workspace.css`、`management.css`），`index.html` 相应引用。
   - `index.html` 按元素缩进换行。
   - 只改格式与上述缺陷，不改其他行为；改完单元测试与 e2e 必须仍然通过。
   - `web/vendor/` 不动。在 `verify.cjs` 中加一项检查：`web/` 下自有 `.js`、`.css`、`.html`（不含 vendor、tests/screenshots）单行不超过 160 字符。
5. **走查脚本**：
   - 工作台截图前等列表渲染完成（列表内出现目标材料）。
   - 增加首页、示例工作台两张截图（两种分辨率）。

## 完成定义

- `node web/tests/verify.cjs` 通过（含新的行长检查）。
- `node web/tests/e2e-prototype.cjs` 脚本更新完毕。沙箱里起不了浏览器就不跑，在回话中说明，由 Claude 在沙箱外运行。
- 回话只写：每条问题的处理结论与文件:行号、裁决、未验证项。不贴源码。进度写 `qa/dispatch/T2-frontend.progress.md`（追加「R1」一节）。

## 文件归属

- 可改：`web/**`（`web/vendor/` 只读）、`qa/dispatch/T2-frontend.progress.md`。
- 禁碰：`server/**`、`docs/**`、`AGENTS.md`、`README.md`、`design/**`、`dist/**`、`config*.json`。
