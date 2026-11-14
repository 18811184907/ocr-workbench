# 续做：V2-deploy（上次进程中断）

上一次执行在中途被中断，工作区里保留了你已写的代码和 `.dispatch/v2-deploy.progress.md`。请：

1. 先读 `.dispatch/v2-deploy.progress.md` 与 `git status`、`git diff`，弄清已完成和未完成的部分；不要推倒重来。
2. 契约有修订：读 `docs/CONTRACT-v2.md` 第 7 节「修订记录」。修订 1：`PageDetail` 增加 `model_text`；新增 `PUT /documents/{id}/order` 调整页序与审计动作 `page_reorder`。
3. 然后按原派发说明（下文全文）完成全部目标与完成定义。其他两路执行者也在同时续做，文件归属不变。

补充：独立 Python 已由 Claude 下载并校验：`e:/大模型/OCR/runtime-linux/cpython-3.12.16+20261110-x86_64-unknown-linux-gnu-install_only.tar.gz` 与同名 aarch64 包。让 `build-linux.ps1`/`build-linux.sh` 的 `--with-python` 同时接受目录或这种 tar.gz，并支持 `--arch x86_64|aarch64` 产出 `dist/ocr-workbench-<version>-linux-<arch>.tar.gz`。如沙箱读不到该路径，在回话中说明，由 Claude 在外部打包。

---

# 任务 V2-部署：Linux 内网部署脚本与运维文档

工作目录 `e:\大模型\OCR\ocr-app`。先读 `AGENTS.md`（编码规则强制）、**`docs/CONTRACT-v2.md`（尤其第 1、2、5 节：数据目录、配置键、manage.py 子命令）**、现有 `build-portable.ps1`、`README.md`。

## 目标

在 `deploy/` 下提供让行内运维在**离线 Linux 服务器**上一次装好、能升级、能备份恢复的全套材料。目标系统：x86_64 与 aarch64（鲲鹏），发行版覆盖麒麟 V10、统信 UOS、openEuler、CentOS 7/8、Ubuntu 20.04+。服务器需自带 Python 3.8+；若只有更低版本，脚本给出明确中文提示与解决办法（安装发行版的 python38/python3.9 包，或使用打包时附带的独立 Python，见第 6 条）。

1. `deploy/install.sh`（bash，`set -euo pipefail`，需 root，可重复执行）：
   - 检查 Python ≥3.8（依次尝试 `python3.12 … python3.8 python3`，以及包内 `runtime/python/bin/python3`），检查 sqlite3 模块可用、SQLite 版本 ≥3.8（WAL）。
   - 建系统用户 `ocr`（nologin）、目录：程序 `/opt/ocr-workbench`、配置 `/etc/ocr-workbench`（0750，config.json 0640 root:ocr）、数据 `/var/lib/ocr-workbench`（0750 ocr:ocr）。
   - 复制程序文件；首次安装从 `config.example.json` 生成配置，交互式询问模型地址、模型名、API Key（可留空）、监听地址与端口（默认 127.0.0.1:8765；无 nginx 时提示可改 0.0.0.0），支持 `--non-interactive` 加参数或环境变量。
   - 执行 `manage.py init` 创建首个管理员（交互输入密码两次，或 `--admin-password-file`）。
   - 安装并启用 systemd 服务，执行 `manage.py check`，打印访问地址与下一步。
2. `deploy/ocr-workbench.service`：`User=ocr`、`ExecStart=<python> /opt/ocr-workbench/server/app.py --config /etc/ocr-workbench/config.json`、`Restart=on-failure`、`TimeoutStopSec=20`；加固：`NoNewPrivileges=yes`、`ProtectSystem=strict`、`ProtectHome=yes`、`PrivateTmp=yes`、`ReadWritePaths=/var/lib/ocr-workbench`、`ProtectKernelTunables=yes`、`RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX`、`UMask=0027`（CentOS 7 的 systemd 219 不认识的选项要能忽略或用 install.sh 按版本裁剪）。
3. `deploy/upgrade.sh`：校验新包 → `manage.py backup` → 停服务 → 替换程序（保留配置与数据）→ 启动（迁移在启动时自动执行）→ `check`；失败时自动回滚到旧程序目录并提示。
4. `deploy/backup-cron.example`（每日 02:30 `manage.py backup --keep 14`）、`deploy/uninstall.sh`（默认保留数据和配置，`--purge` 才删除，删除前二次确认）。
5. `deploy/nginx.conf.example`：HTTPS 反向代理（证书路径占位）、`client_max_body_size 20m`、`proxy_read_timeout 300s`、`X-Forwarded-For`、HTTP 跳转 HTTPS、安全响应头；并说明需在 config 中设 `cookie_secure=true`、`trusted_proxy=true`。
6. `build-linux.sh`（项目根，bash）与 `build-linux.ps1`（Windows 上打包用，UTF-8 带 BOM）：产出 `dist/ocr-workbench-<version>-linux.tar.gz`，包含 `server/`（不含 tests）、`web/`（不含 tests）、`deploy/`、`config.example.json`、`README.md`、`docs/DEPLOY.md`（若存在）、`VERSION`。可选参数 `--with-python <目录>`：把预先下载好的 python-build-standalone（x86_64 或 aarch64，install_only 版）解到 `runtime/python/`；脚本本身不联网。`.sh` 文件在包内必须是 LF 换行且有可执行权限（`.gitattributes` 已对 `*.cmd` 设 CRLF，你需要为 `*.sh` 加 `eol=lf`）。
7. `deploy/README.md`：中文运维手册，给行内运维看——环境要求、安装（含离线拷贝方式）、首次登录与建账号、配置项说明（逐项）、接模型（改 api_url/model/api_key 后 `systemctl restart`，用 `manage.py check` 验证连通）、HTTPS、备份与恢复演练步骤、升级与回滚、日志查看（`journalctl -u ocr-workbench`）、数据保留说明、常见故障排查（端口占用、权限、SELinux 上下文、防火墙 firewalld/ufw 放行、Python 版本、模型不通、磁盘满）、卸载。

## 完成定义

1. 所有 `.sh` 通过 `bash -n`；若本机有 `shellcheck` 则无 error 级问题（没有就在回话中说明未检查）。可在 Git Bash 下对 install.sh 做 `--dry-run` 模式自测（请实现 `--dry-run`：只打印将执行的动作）。
2. `build-linux.ps1` 在本机能产出 tar.gz，包内 `.sh` 为 LF；列出包内文件清单核对无 tests、无 `config.json`、无 `data/`、无 `__pycache__`。
3. manage.py 尚由后端执行者开发中：脚本按契约第 5 节的子命令与参数调用，不要自己实现 manage.py。
4. 所有含中文的文件通过 `???` 自检；`deploy/README.md` 用 `python "D:/01 project/00 Claude-Codex共享能力层/capabilities/personal/plain-writing/check.py" deploy/README.md --register formal` 检查 error 清零。
5. 每 3 步追加 `.dispatch/v2-deploy.progress.md`，裁决写「裁决：决定；理由；错了代价」。
6. 回话只写结论、文件:行号、检查结果、裁决、契约问题、遗留，不贴源码。

## 文件归属

- 可写：`deploy/**`（新建）、`build-linux.sh`、`build-linux.ps1`（新建）、`.gitattributes`（只追加 `*.sh` 规则）、`VERSION`（新建，内容 `2.0.0`）。
- 禁碰：`server/**`、`web/**`、`docs/**`、`AGENTS.md`、`README.md`、`config.example.json`、`.dispatch/` 下说明文件、上级目录。

## 边界

不联网下载任何东西；不在本机执行需要 root 的真实安装；脚本里不写死任何密钥或真实模型地址（模型地址只作为交互默认值从 `config.example.json` 读取）。
