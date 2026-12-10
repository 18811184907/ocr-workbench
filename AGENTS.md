# ocr-app 执行约定（Codex 与 Claude 共同遵守）

## 编码（强制）

- 所有文本文件一律 UTF-8 写入。不要用 PowerShell 的 `Set-Content`、`Out-File`、`>` 重定向或管道写含中文的文件（Windows PowerShell 5.1 默认用 ANSI 编码，会把中文变成 `?` 且无法恢复）。用编辑工具或 Python `open(..., encoding='utf-8')` 写。
- 写完含中文的文件后自检：`python -c "import sys;t=open(sys.argv[1],encoding='utf-8').read();assert '???' not in t,'中文丢失'" <文件>`。

## 架构约束

- 后端 `server/` 默认只用 Python 标准库（部署便利的取舍，不是使用者硬性要求；新增第三方包须经使用者同意并随安装包离线附带），兼容 Python 3.8（便携包内置 32 位 3.8.10 嵌入式运行时）。`server/app.py` 开头的 sys.path 处理不得删除。
- 唯一例外：`server/_vendor/pymysql/`（PyMySQL 1.1.2，MIT），仅在 `db_backend=mysql` 时由 `server/db.py` 导入；不得修改其源码，升级时整体替换并更新 `server/_vendor/README.md`。
- 第二个例外（2026-12-01 使用者拍板）：服务器拆分 PDF 用 `pypdfium2==4.30.1` 与 `Pillow==10.4.0`，作为可选依赖放在应用根目录 `lib/`（不入库，由打包脚本从仓库外 `../runtime-wheels/` 解压），仅由 `server/pdf_render.py`、`server/pdf_split.py` 导入；缺失时降级为浏览器 pdf.js 拆分。不得再引入其他第三方包。
- 数据库两种后端（SQLite、MySQL）共用 `server/db.py` 的接口：业务 SQL 写 `?` 占位符，upsert 用 `db.insert_ignore`/`db.upsert`，异常用 `db.IntegrityError`/`db.OperationalError`/`db.is_busy`，不直接引用 `sqlite3`（`server/db.py`、`server/manage.py` 除外）；`settings` 表的 `key` 列写成 `` `key` ``。SQLite 写法须兼容 3.8（部署脚本的最低要求）。
- 前端无构建步骤，classic script，Chrome/Edge 80+；第三方库只能用 `web/vendor/` 中已有的（见其 README），不引外网资源。
- 接口以 `docs/CONTRACT-v2.md`（含修订 15）为准；界面以交互原型 `design/prototype/` 为准（2026-11-18 起，旧 `docs/UI-DESIGN.md`、`docs/VISUAL-SPEC.md` 作废）。原型与契约冲突时以契约为准，原型里的演示说明文字不进正式界面。
- 文件名、识别文本等用户数据一律 textContent；Markdown 渲染结果必须经 DOMPurify 净化后才可插入。
- 原件定位只使用模型返回的 `PageDetail.regions`，按字符偏移匹配；无有效坐标或文字已被人工修改时停用定位，界面不得调用图像估算定位。保留的 core 算法只供后续研究复用。

## 验证

- 后端：`python -m unittest discover -s server/tests`
- 改动数据层时两种后端都要跑：设 `OCR_TEST_DB=mysql` 及 `OCR_TEST_MYSQL_*` 再跑一遍同一命令（本机测试库由 Claude 提供，沙箱连不上时交 Claude 运行）。
- 前端：`node web/tests/verify.cjs`；浏览器走查 `node web/tests/e2e-prototype.cjs`（沙箱内起不了浏览器时交 Claude 在沙箱外运行）。
