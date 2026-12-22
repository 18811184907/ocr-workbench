# 文档识别核对台

银行内网使用的多用户 OCR 系统。经办人上传图片或 PDF，服务器逐页调用行内 PaddleOCR-VL-1.6 识别，经办人对照原件逐页核对、修改，确认整份核对后复制或导出；数据保存在服务器，所有操作留审计记录。界面以交互原型 `design/prototype/`（需求说明书 V1.1）为准。当前版本见 `VERSION`。

## 功能

- 登录与权限：系统内账号，分经办和管理员两种角色。经办只能看自己的材料；管理员可查看全部历史和审计，但不能修改他人的识别结果。
- 首页：上传 PDF、PNG、JPG、WebP（默认单文件不超过 30 MB、PDF 不超过 30 页，加密 PDF 拒收）；五类虚构示例可在本地体验，不保存。
- 工作台：左栏为最近上传与我的收藏，可按名称搜索、按文件类型和识别状态筛选、按时间排序；中间原件逐页预览（缩放 60%–200%）；右侧为识别全文（文档解析与 JSON 两种视图），可编辑本页（自动保存）、查看模型原文、恢复本页。
- 识别与异常：服务器排队逐页识别，页状态分待识别、排队中、识别中、识别完成、空结果、可能截断、识别失败、已取消；可重试异常页或整份重新识别，含人工修改的页不会被覆盖。
- 核对：全部页识别结束且文本不为空才能确认整份核对；空结果页或截断页须人工补录并在弹窗中确认。核对后再修改会自动退回待核对。
- 复制与导出：复制整份全文或 JSON，导出 TXT 或 JSON，导出次数登记在案。
- 历史记录：按名称、类别、核对状态、识别状态、日期查询，管理员可按经办人筛选，可重新打开材料。
- 设置（仅管理员）：模型配置（登记多个模型、选定当前使用的一个，支持 OpenAI 兼容接口与 Anthropic 接口，附常用服务商预设和测试连接）；运行参数（超时、并发、页图分辨率、上传与配额限制、保留期、密码策略）；账号管理；审计查询与导出；运行状态。均保存即生效。
- 数据保留：原件默认保留 90 天后自动清理，识别文本和审计记录长期保留；支持每日备份与恢复。

## 部署

| 场景 | 安装包 | 说明 |
|---|---|---|
| Linux 服务器（正式使用） | `dist/ocr-workbench-<版本>-linux-x86_64.tar.gz`、`...-linux-aarch64.tar.gz` | 自带 Python，按 `deploy/README.md` 安装为 systemd 服务 |
| Windows 单机试用 | `dist/OCR-Workbench-Portable.zip` | 解压后双击 `start.cmd`，首次运行按提示创建管理员；`start-mock.cmd` 为模拟模式 |

Linux 安装要点（详见 `deploy/README.md`）：

```text
tar xzf ocr-workbench-<版本>-linux-x86_64.tar.gz
cd ocr-workbench-<版本>
sudo ./deploy/install.sh                 # 经 nginx HTTPS 反向代理时加 --behind-proxy
```

PDF 拆页：安装包带上 `pypdfium2` 与 `Pillow`（放在程序目录 `lib/`）时，PDF 整份上传到服务器，由服务器在后台逐页拆成图片，拆出一页就开始识别一页，上传完即可关闭网页；缺少这两个组件时自动退回浏览器拆页（pdf.js）。打包方法：

- Linux：`./build-linux.sh --with-python <运行时> --with-wheels ../runtime-wheels/linux-x86_64-cp312`（aarch64 换对应目录并加 `--arch aarch64`）。组件按 manylinux2014 编译，目标系统 glibc 须不低于 2.17；只对内置 Python 3.12 生效。
- Windows 便携包：`build-portable.ps1` 自动解压 `..\runtime-wheels\win32-cp38\` 中的 wheel，目录不存在时给出提示并退回浏览器拆页。
- 是否生效看管理页「统计」中的「服务器拆分 PDF」。同时拆分的份数由设置 `pdf_split_concurrency` 控制（默认 1，最大 4）。

接入模型：管理员登录后进入「设置 → 模型配置」，点「新增模型」，选服务商预设（或「自定义 OpenAI 兼容接口」），填写接口地址、模型名称和密钥，点「测试连接」。通过后保存，再在页面上方「识别模型」下拉中选中它，之后开始识别的页即用该模型，不需要重启。「分类模型」下拉单独指定智能分类所用模型。每个模型可单独设超时秒数和并发上限，留空沿用运行参数的全局值。复杂文件（表格多、多栏、表单）可走「复杂版面」模式：先在模型服务器部署 PaddleOCR-VL 产线服务（见 [docs/deploy-layout-service.md](docs/deploy-layout-service.md)），在模型库新增协议为「PaddleOCR 版面分析服务」的模型，并在「复杂版面服务」中选中；再在「材料类别」里给复杂类别打开「复杂版面」开关，经办人上传时也可对单份材料勾选或取消。

材料类别：首次正式启动时自动预置九类（证照证件、银行流水、票据凭证、财务报表、合同协议、贸易单据、业务表单、通用文档、其他材料），银行流水、财务报表、合同协议默认开启版面分析；旧库中能按名称归入九类的启用类别改为停用，历史材料仍显示原类别。每类可在「材料类别」页单独指定识别模型、提示词（可一键填入建议提示词）、是否版面分析和所用版面分析服务。材料提交时即固定所用模型与提示词，之后修改类别配置只影响新材料。智能分类失败的材料归入「其他材料」。版面分析失败默认直接报错，不悄悄改用常规识别，可在运行参数中开启回退。

- 模型须支持图片输入。接口地址填到 `/v1` 即可，系统自动补全调用路径，表单下方显示实际调用地址。
- 测试失败时显示服务商返回的原始报错（如密钥无效、模型不存在），据此修改。
- 地址不是本机或内网时标「外部服务」，启用前需确认：材料图片会发送到该服务。
- 配置文件或环境变量 `OCR_API_URL` 等预置的模型显示为不可删除的「默认模型」，环境变量预置的项在界面上只读。
- 以 `--mock` 启动时识别不调用模型，只有「测试连接」会真实请求所填地址；要实际识别，去掉 `--mock` 启动。

## 配置

配置文件为 JSON（Linux 默认 `/etc/ocr-workbench/config.json`，Windows 为程序目录下 `config.json`），环境变量 `OCR_*` 可覆盖同名项。以下运行参数也可在管理页「设置」中修改并即时生效（优先级：环境变量 > 界面 > 配置文件 > 默认值），全部项见 `docs/CONTRACT-v2.md` 第 7 节修订 7、8、9。常用项：

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `max_tokens` | 4096 | 单页输出上限，达到上限的页标为「可能截断」 |
| `timeout_seconds` | 180 | 单次调用模型的超时秒数（模型配置里可按模型覆盖） |
| `max_concurrency` | 4 | 同时识别的页数（模型配置里可按模型再设上限） |
| `max_documents_per_batch` / `max_pages_per_batch` | 200 / 2000 | 每人每日新建的材料数与页数上限 |
| `export_merge_limit` | 20 | 历史记录页一次合并导出的材料数上限（2～100） |
| `max_file_bytes` / `max_pages` | 300 MB / 500 | 单个文件大小与页数上限 |
| `pdf_split_concurrency` | 1 | 服务器同时拆分的 PDF 份数（1～4） |
| `min_free_disk_mb` | 1024 | 数据目录剩余空间低于此值时拒绝上传 |
| `cookie_secure` / `trusted_proxy` | false / false | 经 HTTPS 反向代理部署时均设为 true |

监听地址、端口、数据目录、Cookie 与反向代理等启动项只在配置文件中设置。

### 数据库

默认使用 SQLite，数据库文件为数据目录下的 `ocr.db`，无需另装数据库。服务器部署可改用 MySQL（8.0.16 及以上，建议 8.4 LTS），在配置文件中设置：

```json
{
  "db_backend": "mysql",
  "mysql_host": "数据库地址",
  "mysql_port": 3306,
  "mysql_user": "ocr_app",
  "mysql_database": "ocr",
  "mysql_ssl": true,
  "mysql_ssl_ca": ""
}
```

- 密码写在配置文件的 `mysql_password` 或环境变量 `OCR_MYSQL_PASSWORD` 中，不写入日志，也不在接口返回中出现。
- 默认用 TLS 连接。MySQL 8.4 默认的 caching_sha2_password 认证在非 TLS 连接下依赖 cryptography 库，程序未附带；确需关闭 TLS 时，由 DBA 为该账号改用 mysql_native_password。`mysql_ssl_ca` 填 CA 证书路径后会校验服务端证书。
- 已有 SQLite 数据迁到 MySQL：停服务后执行 `python3 server/manage.py --config <配置> migrate-to-mysql --from <原数据目录>`，命令逐表核对行数并保留原 id。
- MySQL 模式下 `manage.py backup` 只负责打包原件图片，数据库部分调用 `mysqldump` 导出（找不到时以非零退出提示），建议由 DBA 按行内规范备份数据库。
- 原件图片仍存放在数据目录 `images/` 下，两种数据库都一样。
- 建库、授权和迁移的完整步骤见 `deploy/README.md`「改用 MySQL」。

## 安全说明

- 密码采用 PBKDF2-SHA256 加盐存储；连续 5 次输错锁定 15 分钟；30 分钟无操作自动退出；首次登录强制修改临时密码。
- 应用日志不记录识别文本、密码、模型密钥和 Cookie；审计记录只追加、不可修改，编辑操作只记字数与行数变化。
- 界面登记的模型密钥存于数据库，接口从不回显；数据库备份包含这些密钥，备份文件应按密钥同等级别保管。
- 默认只监听 127.0.0.1，建议经 nginx 提供 HTTPS 后对内网开放（示例见 `deploy/nginx.conf.example`）。

## 开发验证

```text
python -m unittest discover -s server/tests      # 后端单元与接口测试
# MySQL 下再跑一遍：设 OCR_TEST_DB=mysql 与 OCR_TEST_MYSQL_HOST/PORT/USER/PASSWORD（账号需能建删 ocr_ 开头的库）
node web/tests/verify.cjs                        # 前端单元测试与静态检查
node web/tests/e2e-prototype.cjs                 # 无头 Edge 全流程走查（启动临时模拟服务），截图在 web/tests/screenshots/proto
# MySQL 下走查：E2E_EXTRA_CONFIG='{"db_backend":"mysql","mysql_database":"ocr_e2e",...}'（需空库）
python deploy/test_deploy.py                     # 部署脚本检查
```

接口约定以 `docs/CONTRACT-v2.md` 为准（最新为修订 15），界面以 `design/prototype/` 为准，实施计划见 `docs/plans/2026-11-18-prototype-system.md`。

## 尚未完成

- 尚未在 Linux 实机（麒麟、统信、openEuler、CentOS 等）完成安装演练。
- 尚未用真实模型地址联调：PDF 页图分辨率、`max_tokens` 是否够用、表格输出格式需用脱敏样本验证。
- 需求说明书 V1.1 第 4.2 节的评审待定事项尚未评审，系统按计划文件「范围决定」表中的默认做法实现。
