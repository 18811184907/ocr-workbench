# T19 结果区交回记录

实现已写入当前分支 `feat/prototype-system`，未切换分支、未提交。前端完整检查和后端完整测试通过；浏览器流程因 CDP 初始化超时未通过，交 Claude 在隔离环境外执行。未调用真实模型、未连接非本机数据库，未改 vendor、design、dist 或配置。

## 逐项目标

| 目标 | 结论与位置 |
| --- | --- |
| 分块纯函数 | `web/core.js:329`：`resultBlocks(value, lexer)` 返回 type/source/start/end，显式接收 lexer，区分 title/heading/table/text；保留 CRLF 字符位置，忽略仅含空格和换行的块；支持中文和阿拉伯数字条款号。旧 readingBlocks 已删除，原测试相应更新。 |
| 安全渲染 | `web/core.js:373`：各块经 marked.parser、DOMPurify 后生成 DocumentFragment；标签采用允许清单，并明确禁用 img/style/iframe/form/input/svg/math 等标签；属性允许清单为空，禁止 style/href/src 等属性，链接不可跳转。 |
| 区块卡片与操作 | `web/workspace.js:358`：卡片按原文顺序显示，悬停或键盘聚焦显示类型与复制/编辑；只读材料无编辑按钮，识别处理中沿用现有只读判断；编辑跳转全文编辑器、选中对应范围并根据换行与宽度定位滚动。 |
| 复制 | `web/core.js:387`：表格从净化后的 DOM 单元格取纯文本，以制表符分列、换行分行；其他区块复制渲染后的纯文本。 |
| 表格、字号与样式 | `web/responsive.css:454`：结果区专用样式，细边框、表头浅底加粗、左对齐、表格局部横向滚动，字号继承正文；静态阅读时区块描边和标签隐藏，触屏保留可操作入口。空结果提示保持原有文字。 |
| 离线图标 | `web/index.html:7`：接入 Tabler Icons CSS；结果工具栏、文档解析/JSON 页签和原件翻页按钮换为指定图标，按钮原 id/title/aria-label 保留。点击区域 32px。marked、DOMPurify 以本地 classic script 加载。 |
| 模拟表格 | `server/ocr_client.py:75`：仅模拟分支中，小写 table 文件名返回表头、两行数据和说明；fail/blank/long 行为优先级及普通模拟结果不变。 |
| 接口说明 | `docs/CONTRACT-v2.md:247` 追加修订 13；`AGENTS.md:14`、`README.md:97` 仅更新版本标记。 |

## 裁决

- 裁决：全部区块解析并净化后渲染；理由：按派发要求显示 Markdown 内容；错了代价：需以真实浏览器确认各类恶意输入处理。进度文件中早期“仅表格渲染 HTML”的取舍已撤销。
- 裁决：自有 CSS 指定现有 WOFF2 字体，不修改 vendor 的后备格式引用；理由：vendor 只分发 WOFF2，Chrome/Edge 80 支持该格式；错了代价：不支持 WOFF2 的更旧浏览器无法显示图标。
- 裁决：保留现有 CDP 测试框架；理由：派发指定扩展现有脚本，不新增测试依赖；错了代价：本环境 CDP 超时导致浏览器证据需 Claude 补跑。
- 裁决：不新增 `.codex/portable-checks.json`；理由：本次文件归属不含该目录；错了代价：portable 验证入口未完成，不能声明该入口通过。

## 测试证据

- 测试先行：新增前端测试最初因 resultBlocks 未实现失败；模拟表格测试最初因表格行数 0 失败；实现后同组测试通过。另补第12条等编号测试，先观察 title/heading 判定失败，再扩展识别规则。
- `node web/tests/verify.cjs`：72 项测试通过；含自有 JS/CJS 语法、行长、DOM id、资源、无外网引用、不安全 HTML 写入和字体资源检查。测试入口包括 `web/tests/result-view.test.cjs:6`、`web/tests/workspace.test.cjs:16`、`web/tests/verify.cjs:45`。
- `python -m unittest discover -s server/tests`：退出码 0，238 项，跳过 12 项，耗时 491.993 秒；新增模拟分支测试见 `server/tests/test_mock_table.py:8`。本次没有数据层改动，未运行 MySQL 测试。
- `node web/tests/e2e-prototype.cjs`：退出码 1，`CDP timeout: Page.enable`，发生在打开页面之前；未到达 T19 截图步骤。新增流程 `web/tests/e2e-prototype.cjs:7` 包含模拟表格三行、悬停复制、制表符内容、字号、编辑选区、script/img/链接/style 恶意输入和 `p.shot('result-table',...)`。
- portable 验证器：因仓库没有 `.codex/portable-checks.json` 拒绝执行，未通过；没有用前述单独测试冒充此入口通过。
- `git diff --check`：通过。含中文的改动已按 UTF-8 核对；AGENTS.md 原有问号检测示例保持原样。
- 新改 Python 文件经 AST 的 Python 3.8 语法模式检查通过；未在 32 位嵌入式 Python 3.8.10 上实际运行。
- 新增修订 13 文稿已抽至 `qa/dispatch/T19-result-view.language.md` 执行 formal 检查，error 0、warn 0。原说明全文存在先前技术用语提示，本任务未扩大修改范围。
- 结果和进度文稿的 formal 检查：error 0，warn 5；技术用语提示经逐条核对保留。

## Claude 补跑命令与未验证项

目的：在可启动 Chromium 的环境中核对真实表格、安全净化、键盘/悬停、复制、编辑选区及截图。

`node web/tests/e2e-prototype.cjs`

预期截图：`web/tests/screenshots/proto/result-table-1536x900.png`。本次未生成、未进行视觉核对。先关闭其他占用本机 8801/9251 端口的测试进程，再运行。

portable 入口需 Claude 按项目约定配置完整测试参数后运行：`python C:/Users/Hebb/.codex/portable-tools/checks.py verify --project .`。

未验证：真实浏览器 DOM 安全断言、截图布局、实际剪贴板权限、长文本编辑滚动和 Chrome/Edge 80 实机兼容性。测试中的复制使用可观察的 OCRUI.copy 替身核对内容，系统剪贴板权限仍需实际环境确认。作者已自行检查差异，未进行独立审查。

工作区原有 VERSION 修改及 `qa/dispatch/T19-result-view.md` 派发文件未改动。本次浏览器测试提示临时目录 `C:/Users/Hebb/AppData/Local/Temp/ocr-proto-e2e-OsYfKq` 保留，未额外删除工作区外文件。
