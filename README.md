# 文档识别核对台

银行内网使用的多用户 OCR 系统。经办人上传图片或 PDF，服务器逐页调用行内 PaddleOCR-VL-1.6 识别，经办人对照原件核对、修改、抽取字段后导出；数据保存在服务器，所有操作留审计记录。当前版本见 `VERSION`。

## 功能

- 登录与权限：系统内账号，角色分经办和管理员。经办只能看自己的材料；管理员管理账号、查看全部历史和审计，但不能修改他人的识别结果。
- 作业台：单份、批量、合并导入；服务器排队识别，逐页显示状态（完成、空结果、可能截断、失败）；失败页可重试；框选局部重新识别。
- 核对：数字类核对提示（金额、日期、账号、证件号），大小写金额一致性检查，按材料类别抽取结构化字段并校验，核对要点清单，修改对照（模型原文与人工修改的差异）。
- 导出：TXT、Markdown、JSON（含字段与操作记录）、字段 CSV、表格 CSV，可选脱敏导出。
- 历史与管理：按名称、类别、状态、日期、经办人查询历史材料（已结束作业只读）；管理页提供账号、审计查询与导出、保留期设置和运行状态。
- 数据保留：原件默认保留 90 天后自动清理，识别文本、字段和审计记录长期保留；支持每日备份与恢复。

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

接入模型：编辑 `/etc/ocr-workbench/config.json` 中的 `api_url`、`model`、`api_key`（或使用 `--api-key-file` 安装参数），执行 `systemctl restart ocr-workbench`，再运行 `manage.py check` 验证连通。

## 配置

配置文件为 JSON（Linux 默认 `/etc/ocr-workbench/config.json`，Windows 为程序目录下 `config.json`），环境变量 `OCR_*` 可覆盖同名项。全部配置项与默认值见 `config.example.json` 和 `docs/CONTRACT-v2.md` 第 5 节、第 7 节修订 3。常用项：

| 配置项 | 默认值 | 说明 |
|---|---|---|
| `max_tokens` | 4096 | 单页输出上限，达到上限的页标为「可能截断」 |
| `timeout_seconds` | 180 | 单次调用模型的超时秒数 |
| `max_concurrency` | 2 | 同时识别的页数 |
| `max_documents_per_batch` / `max_pages_per_batch` | 200 / 2000 | 每个作业的材料与页数上限 |
| `min_free_disk_mb` | 1024 | 数据目录剩余空间低于此值时拒绝上传 |
| `cookie_secure` / `trusted_proxy` | false / false | 经 HTTPS 反向代理部署时均设为 true |

原件保留天数、会话空闲时长在管理页「设置」中修改。

## 安全说明

- 密码采用 PBKDF2-SHA256 加盐存储；连续 5 次输错锁定 15 分钟；30 分钟无操作自动退出；首次登录强制修改临时密码。
- 应用日志不记录识别文本、字段值、密码和 Cookie；审计记录只追加、不可修改，编辑操作只记字数与行数变化。
- 默认只监听 127.0.0.1，建议经 nginx 提供 HTTPS 后对内网开放（示例见 `deploy/nginx.conf.example`）。

## 开发验证

```text
python -m unittest discover -s server/tests      # 后端单元与接口测试
node web/tests/verify.cjs                        # 前端单元测试与静态检查
node web/tests/e2e-all.cjs                       # 无头 Edge 全流程走查（启动临时模拟服务），截图在 web/tests/screenshots
python deploy/test_deploy.py                     # 部署脚本检查
```

接口约定以 `docs/CONTRACT-v2.md` 为准，界面设计见 `docs/UI-DESIGN.md`、`docs/VISUAL-SPEC.md`。

## 尚未完成

- 尚未在 Linux 实机（麒麟、统信、openEuler、CentOS 等）完成安装演练。
- 尚未用真实模型地址联调：PDF 页图分辨率、`max_tokens` 是否够用、表格输出格式需用脱敏样本验证。
- 原件上的字段坐标定位依赖模型输出坐标，目前仅支持跳转到所在页并在文本中高亮。
