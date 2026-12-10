# OCR 工作台 Linux 离线运维手册

本手册面向行内 Linux 运维人员，适用于 v2。根目录 README 尚含 v1 的临时存储描述；v2 数据以本手册和接口约定为准。上线前须在与生产相同的架构、发行版上完成安装、模型识别、备份恢复和升级演练。

## 环境要求

- 目标架构：x86_64 或 aarch64（鲲鹏），两种架构分别准备运行时。
- 目标发行版：麒麟 V10、统信 UOS、openEuler、CentOS 7/8、Ubuntu 20.04+，使用 bash、systemd、util-linux（runuser）、标准文件工具。
- Python 3.8+，包含 sqlite3，SQLite 3.8+。安装程序依次尝试 python3.12 至 python3.8、python3、包内 runtime/python/bin/python3，并实际导入 sqlite3。
- 数据目录使用支持 SQLite WAL 锁机制的本地磁盘，不放在 NFS 共享盘。容量按原件、数据库、备份、升级留存目录和恢复临时副本合计预留。
- 安装、升级、卸载需要 root。应用以 nologin 的 ocr 用户运行，程序由 root 管理。服务器时区应按行内标准设置，并通过内网时间源同步。
- 未附运行时且系统 Python 过低时，通过批准的离线软件源安装发行版 python38/python3.9 及其 sqlite 支持包；不要替换系统 Python。也可在打包时附带同架构、适配目标 glibc 的独立 Python。

本材料未在上述全部发行版实装。CentOS 7 的 systemd 219 使用 ProtectSystem=full、ReadWriteDirectories，裁剪 ProtectKernelTunables、ProtectKernelModules、RestrictNamespaces、LockPersonality 和 SystemCallFilter；较新版本按支持版本保留各项加固。所有版本保留清空能力集和 PrivateDevices。219 的文件系统只读范围较窄，应依靠程序目录 root 所有权和 0755/0644 权限补充限制。

## 离线打包与拷贝

打包机需要 Python 3.9+。脚本只读取本地文件并写 dist，不下载组件。无运行时的包可跨两种架构使用；附运行时的包只能用于对应架构。打包前先核实 server/manage.py 已合流；安装会拒绝缺少该文件的包。

```bash
bash build-linux.sh --dry-run
bash build-linux.sh
bash build-linux.sh --arch x86_64 --with-python /path/to/extracted/python
bash build-linux.sh --arch aarch64 --with-python /offline/cpython-aarch64-install_only.tar.gz
```

Windows 执行：

```powershell
powershell -ExecutionPolicy Bypass -File build-linux.ps1
powershell -ExecutionPolicy Bypass -File build-linux.ps1 -Arch x86_64 -WithPython C:\offline\python
powershell -ExecutionPolicy Bypass -File build-linux.ps1 --arch aarch64 --with-python C:\offline\cpython-aarch64-install_only.tar.gz
```

`--with-python` 接收 python-build-standalone install_only 的 tar.gz，或已解压目录（内含 bin/python3，也接受其上一级含 python/ 的目录）。`--arch x86_64|aarch64` 指定目标架构，默认 x86_64；打包器检查 Python 的 Linux ELF 架构，不匹配则拒绝。压缩包直接读入归档，不向工作区解压；拒绝越界路径、链接和特殊文件。Windows 参数同时接受 -WithPython/-Arch 与 --with-python/--arch。通过批准的渠道预先取得运行时并校验发布方摘要，不把 Windows Python 放进 Linux 包。应在目标发行版验证动态链接库和架构；脚本不保证任意运行时的 glibc 兼容性。

产物为 dist/ocr-workbench-2.0.0-linux-x86_64.tar.gz 或 dist/ocr-workbench-2.0.0-linux-aarch64.tar.gz。包内 manifest.json 校验普通文件完整性，不能代替来源认证。请通过内网文件传输或审批后的移动介质拷贝，在两端计算 sha256sum 比较，避免在工单中附带配置密钥或密码文件。

```bash
sha256sum ocr-workbench-2.0.0-linux-x86_64.tar.gz
mkdir -p /srv/ocr-release/2.0.0
tar -xzf ocr-workbench-2.0.0-linux-x86_64.tar.gz -C /srv/ocr-release/2.0.0
cd /srv/ocr-release/2.0.0
bash deploy/install.sh --dry-run
sudo bash deploy/install.sh
```

安装程序询问模型地址、名称、可留空的 API Key、监听地址和端口；模型默认值只从随包示例读取。默认 127.0.0.1:8765。生产必须经 nginx，不要直接监听 0.0.0.0；防火墙只允许批准的终端网段访问 nginx。

非交互安装先使用安全编辑器创建仅 root 可读的密码文件，内容为单行初始密码，以换行结束，不把密码写进命令历史。首次密码至少 8 位且含字母和数字，不能与用户名相同。

```bash
sudo chmod 600 /root/ocr-admin.password /root/ocr-api.key
sudo bash deploy/install.sh --non-interactive --admin-username admin \
  --admin-password-file /root/ocr-admin.password --api-key-file /root/ocr-api.key \
  --behind-proxy --host 127.0.0.1 --port 8765
```

模型参数使用 `--api-url`、`--model`、`--api-key-file`；API 密钥也可在交互提示中输入。安装拒绝其他用户可访问的密钥或管理员密码文件，也拒绝链接文件，建议权限 0600。环境变量 OCR_API_URL、OCR_MODEL、OCR_API_KEY 可用于受控环境注入；监听支持 OCR_HOST、OCR_PORT，管理员名支持 OCR_ADMIN_USERNAME。首次生成配置后保留已有模型参数；再次指定 `--api-key-file` 会更新已有配置中的 api_key，去掉行尾 CRLF，保持配置为 0640 root:ocr。`--behind-proxy` 同时设置 cookie_secure=true、trusted_proxy=true，重复安装也会更新这两个值；使用前须配置 HTTPS 代理并限制绕过代理的直连。凭据文件使用后按行内制度处理。

安装目录与权限：

| 路径 | 用途与权限 |
|---|---|
| /opt/ocr-workbench | 程序 root 所有；.python 指向选中的系统或包内解释器 |
| /etc/ocr-workbench | 0750 root:ocr |
| /etc/ocr-workbench/config.json | 0640 root:ocr，包含模型密钥 |
| /var/lib/ocr-workbench | 0750 ocr:ocr；ocr.db、images/、backups/ |

重复安装保留程序、配置和账号，仅复核初始化并启用服务；版本替换使用 upgrade.sh。已有 ocr 账号必须不是 root 且 shell 为 nologin。不要把选中的系统解释器装在 /root 或普通用户家目录，ProtectHome 会阻止读取。

## 首次登录与建账号

使用安装时创建的管理员登录。首个管理员由 init 创建，约定规定无需强制改密；仍应遵守行内口令制度。管理员在账号管理界面创建 operator 或 admin，临时密码只显示一次，通过批准渠道交付。新建、重置账号首次登录必须修改密码。不得共用管理员账号；不能禁用或改为普通操作员最后一个启用管理员。

命令行应以 ocr 用户执行，避免数据库变成 root 所有。以下操作会输出临时密码，应在受控终端执行，避免录屏、日志和工单泄露。

```bash
sudo -u ocr /opt/ocr-workbench/.python /opt/ocr-workbench/server/manage.py create-user \
  --username operator01 --display-name 操作员 --role operator --config /etc/ocr-workbench/config.json
sudo -u ocr /opt/ocr-workbench/.python /opt/ocr-workbench/server/manage.py reset-password \
  --username operator01 --config /etc/ocr-workbench/config.json
```

## 配置项

运行参数在管理页设置，保存后立即生效，无需重启。取值顺序为环境变量 OCR_*、界面保存值、配置文件、内置默认；环境变量锁定的项在界面只读。恢复某项会删除界面保存值，回落到配置文件或内置默认。正在识别的页继续使用原参数；下调并发只限制新开始的页。

配置文件主要保留启动和网络安全项。旧的运行参数仍可作为备选配置，未被界面或环境变量覆盖时生效。修改配置文件前备份到受控目录，使用 sudo 编辑，保持 root:ocr 0640，重启服务后执行 check。systemd 默认不继承安装终端环境，环境变量需通过受限权限的服务配置注入，不把密钥写入可公开读取的 unit。

| 键 | 用途与默认值 | 界面可改 |
|---|---|---|
| api_url | 模型完整接口地址；首次安装取示例，不在本手册写真实地址 | 是 |
| api_key | 模型密钥，可为空 | 是 |
| model | 模型标识，取示例默认值 | 是 |
| prompt | 识别提示词，示例 OCR: | 是 |
| max_tokens | 单页输出上限，示例 4096；达到上限需人工检查截断 | 是 |
| timeout_seconds | 模型超时 180 秒；后端同时接受 timeout 别名，主键优先 | 是 |
| max_concurrency | 模型并发，示例 4，按模型承载能力调整 | 是 |
| queue_wait_seconds | 排队等待上限 300 秒 | 否 |
| max_region_concurrency | 局部识别独立并发，默认 1；每用户同时最多 1 个请求 | 是 |
| max_documents_per_batch / max_pages_per_batch | 每个 open 作业最多 200 份、2000 页；超过返回 413 QUOTA_EXCEEDED | 是 |
| min_free_disk_mb | 默认 1024 MiB；剩余空间低于该值时上传返回 507 DISK_FULL | 是 |
| max_connections | 最大并发连接线程 128；超出直接关闭连接或返回一次 503 后关闭 | 否 |
| header_timeout_seconds | 请求头整体读取时限，默认 15 秒；超时关闭连接 | 否 |
| body_timeout_seconds | 请求体整体读取时限，默认 60 秒 | 否 |
| upstream_retries | 重试 1 次；后端同时接受 retries 别名，主键优先 | 是 |
| max_image_bytes | 单页图片上限，示例 15728640 字节（15 MiB） | 是 |
| max_pages / max_file_bytes | 默认单份 500 页、314572800 字节（300 MiB），页数最多可设 2000；服务器可拆分时整份 PDF 流式上传、服务器逐页拆分，否则浏览器转页图后逐页上传 | 是 |
| host | 监听地址，默认 127.0.0.1 | 否 |
| port | 监听端口，默认 8765，范围 1–65535 | 否 |
| data_dir | 安装固定 /var/lib/ocr-workbench；修改需同时调整服务可写路径、备份和恢复流程 | 否 |
| cookie_secure | 默认 false；HTTPS 代理部署设 true | 否 |
| trusted_proxy | 默认 false；本机可信 HTTPS 代理设 true，禁止客户端绕过代理直连 | 否 |
| mock | 默认 false；true 为模拟模式，不能用作真实模型验收 | 否 |
| image_retention_days | 默认 90，范围 1–3650 天 | 是 |
| session_idle_minutes | 管理界面设置，默认 30，范围 5–480 分钟；会话绝对时长 12 小时 | 是 |
| pdf_long_edge / image_long_edge | 默认 2000 / 2560 像素；PDF页图和图片缩放长边 | 是 |
| password_min_length / password_require_mix | 默认 8 位且同时含字母数字；最小长度可设 6–64 位 | 是 |
| service_user | 默认 ocr；恢复时使用的服务账号 | 否 |

### 接入模型

登录管理页 → 设置 → 模型，填写批准的内网模型地址、模型名称和密钥，先点“测试连接”，通过后保存。测试使用未保存的输入，不会更改当前参数；同一时间只允许一次测试。保存后新请求使用新参数，无需重启。密钥只写入，不会回显；恢复该项会删除界面密钥并回落到配置文件中的密钥。

确认启动配置 mock=false；模拟模式会直接报告测试通过，不能作为真实模型接入验收。测试连接和 check 都会访问所配置的模型，须使用已批准的内网目标。

配置文件方式作为备选：可在 config.json 中设置 api_url、model、api_key，前提是对应项未被界面或环境变量覆盖；修改后重启服务并检查。安装参数 --api-key-file 行为不变，仍更新配置文件中的密钥，不会覆盖界面保存值。若要使用该文件值，应先在界面恢复密钥项。

```bash
sudo systemctl restart ocr-workbench
sudo -u ocr /opt/ocr-workbench/.python /opt/ocr-workbench/server/manage.py check --config /etc/ocr-workbench/config.json
```

check 使用当前生效值，逐项输出配置、权限、空间和模型连通性，失败退出码非 0。通过后还需登录上传脱敏样本，核对识别、编辑、导出和权限。

## 改用 MySQL

默认继续使用 SQLite；install.sh、upgrade.sh 不强制切换数据库。MySQL 要求 8.0.16 及以上，建议使用 8.4 LTS。改库前停止服务，保留 SQLite 数据和配置备份。以下步骤会创建数据库和账号、写入目标库并复制图片，应在维护窗口执行。

由数据库管理员（DBA）在目标实例创建库和专用账号，仅授权该库。示例账号来源限定为应用所在主机；若数据库独立部署，将 localhost 换为批准的应用主机地址，密码通过受控渠道设置。

```sql
CREATE DATABASE ocr DEFAULT CHARACTER SET utf8mb4;
CREATE USER 'ocr_app'@'localhost' IDENTIFIED BY '替换为受控强密码';
GRANT ALL PRIVILEGES ON ocr.* TO 'ocr_app'@'localhost';
```

在原 config.json 对象中加入以下项，其他配置保留，文件权限保持 0640 root:ocr：

```json
{
  "db_backend": "mysql",
  "mysql_host": "127.0.0.1",
  "mysql_port": 3306,
  "mysql_user": "ocr_app",
  "mysql_password": "",
  "mysql_database": "ocr",
  "mysql_ssl": true,
  "mysql_ssl_ca": "",
  "mysqldump_path": ""
}
```

密码可放在受限权限的配置文件，或由 OCR_MYSQL_PASSWORD 注入。环境变量优先；systemd 不继承安装终端的变量，维护命令与服务须使用相同的受控注入方式。mysql_ssl=true 要求 TLS；未提供 mysql_ssl_ca 时不校验证书，提供受信 CA 文件后启用校验。mysqldump_path 留空时从 PATH 查找，也可指定 mysqldump 的绝对路径。

已有 SQLite 数据使用以下命令迁移。目标库的业务表必须全部为空；不要先运行 init 创建管理员。源目录必须含 ocr.db，schema 低于 3 时由工具先升级到 3；高于 3 则拒绝。

```bash
sudo systemctl stop ocr-workbench
sudo -u ocr /opt/ocr-workbench/.python /opt/ocr-workbench/server/manage.py migrate-to-mysql \
  --from /secure/sqlite-data --config /etc/ocr-workbench/config.json
sudo systemctl start ocr-workbench
sudo -u ocr /opt/ocr-workbench/.python /opt/ocr-workbench/server/manage.py check --config /etc/ocr-workbench/config.json
```

迁移按外键顺序逐表复制、保留 id，每批最多 500 行，每表一个事务，最后输出各表行数对照并调整自增值。运行期间持有源、目标数据目录的维护锁；服务端口仍监听时拒绝执行。源目录与配置 data_dir 相同则保留图片；不同时复制 images/，跳过已存在的同名文件，操作前须确认这些文件内容一致。某表失败时该表回滚，已完成的表保留；不要直接重试，应由 DBA 确认后清空目标业务表或换新空库。源数据保留，迁移后应核对登录、历史、收藏、模型配置和审计，再处理旧库。

新装且没有待迁移数据时，可在配置 MySQL 后运行 init 创建管理员。init、create-user、reset-password、purge-now 均使用当前配置后端。MySQL 模式的 check 检查连接、schema 版本、表齐全和 SELECT 1，并继续检查其他部署条件。

MySQL 模式的 backup 打包 images/，若找到 mysqldump，则使用 --single-transaction、--routines=false、--set-gtid-purged=OFF 导出为归档内 mysql.sql。密码仅通过子进程 MYSQL_PWD 环境变量传递，不写入命令行。导出使用与应用相同的 TLS 配置。找不到工具或导出失败时，图片仍归档，退出码非零，并提示「数据库部分未备份，请由 DBA 备份或安装 mysqldump」。--keep 同样生效；升级脚本会在此类备份失败时停止升级。应用账号的单库权限不一定满足实例的 mysqldump 权限要求，应由 DBA 核对导出权限或使用独立备份机制，不扩大应用账号到全实例授权。

MySQL 模式 restore 仅恢复图片，原图片目录改名留存，其他数据文件保留。归档含 mysql.sql 时提示「数据库请由 DBA 用 mysql 客户端导入」，命令不会自动导入数据库，成功退出码为 0。DBA 应在停服窗口核对库名与备份时间，另行导入并协调图片快照。备份含模型密钥及业务数据，须按敏感文件保管。

## HTTPS 代理

离线安装发行版 nginx 包，复制 deploy/nginx.conf.example 到发行版的 nginx 配置目录，替换域名和行内证书路径，私钥仅授权人员可读。旧版 nginx/OpenSSL 不支持 TLSv1.3 时，仅保留 TLSv1.2。不要关闭证书校验解决客户端证书错误。

安装时可用 `--behind-proxy`；已有配置也可手动设置 cookie_secure=true、trusted_proxy=true，host 保持 127.0.0.1。示例将 X-Forwarded-For 覆盖为连接来源，防止客户端伪造首个 IP；若前面还有多层代理，应由网络管理员配置可信来源链。上传限制 24m，请求体超时 60 秒，上游读取超时 300 秒，HTTP 跳转 HTTPS。配置在 nginx 的 http 上下文中加载：登录接口每 IP 10 次/分钟、突发 5 次，其余每 IP 20 次/秒、突发 40 次，超限返回 429；关闭版本号显示。页面资源文件（js、css、字体、图标）由 nginx 直接读 /opt/ocr-workbench/web 提供，带版本号的长期缓存，不占工作台的 128 个连接名额；index.html 和接口仍交工作台（2026-12-10 百人压测：首次打开页面的高峰主要是取资源文件）。限流按来源 IP 计：若终端经代理或地址转换后共用少数出口 IP，多人会挤在同一额度里，需按实际人数调大 ocr_api 的 rate 与 burst，或按网络管理员确认的可信来源改用 X-Forwarded-For 计数。后端另限制每 IP 每分钟 20 次失败登录，账号连续 5 次密码错误锁定 15 分钟。HSTS 启用后浏览器会持续要求 HTTPS，请先确认域名与证书可用。

```bash
sudo nginx -t
sudo systemctl reload nginx
sudo systemctl restart ocr-workbench
```

## 备份与恢复演练

在线备份用 SQLite 备份 API 导出数据库并包含原件，不直接复制正在运行的 ocr.db。默认在数据目录 backups/，备份本身包含敏感数据，限制读取权限并复制到受控异机存储。备份包含模型密钥，按敏感文件保管。界面保存的密钥在 settings 表中，随数据库进入备份包；备份包不含 config.json，配置文件和其中的密钥另按行内制度加密保管。数据库每批 256 页在线复制，不占用全局写锁；数据目录内 .maintenance.lock 在快照固定期间阻止清理，原件固定后即释放，再压缩归档。图片维护期间上传与重试返回 429 BUSY，可稍后重试。中断后若遗留该锁目录，管理员须先确认无备份或清理进程运行，再移除空锁目录；不要在备份进行时移除。

```bash
sudo -u ocr /opt/ocr-workbench/.python /opt/ocr-workbench/server/manage.py backup --keep 14 --config /etc/ocr-workbench/config.json
sudo install -o root -g root -m 0644 deploy/backup-cron.example /etc/cron.d/ocr-workbench
```

任务每天 02:30 按服务器本地时区执行，保留最近 14 份；确认 crond（RPM 系）或 cron（Ubuntu）已启用。结果经 logger 写系统日志，可用 journalctl -t ocr-backup 检查。安装定时任务前人工执行备份并确认退出码、包大小和归档内容。清理旧程序时先确认备份可恢复。

恢复会替换数据，先在隔离演练机使用相同版本程序和独立数据目录验证，禁止在运行中的生产库试验。恢复前另做当前备份并核对目标备份的时间、摘要、版本和权限。

```bash
sudo systemctl stop ocr-workbench
sudo /opt/ocr-workbench/.python /opt/ocr-workbench/server/manage.py restore /secure/ocr-backup-YYYYmmdd-HHMMSS.tar.gz --config /etc/ocr-workbench/config.json
sudo systemctl start ocr-workbench
sudo -u ocr /opt/ocr-workbench/.python /opt/ocr-workbench/server/manage.py check --config /etc/ocr-workbench/config.json
```

restore 按约定要求服务已停，并把原数据目录改名留存，因此以 root 执行以允许修改 /var/lib 下的目录名。恢复前设置 umask 0027，恢复后的数据目录为 0750、数据库和图片为 0640；root 执行时沿用原数据目录所有者，数据目录不存在时使用配置 service_user 指定的服务账号（默认 ocr），也可用 `restore --owner 账号` 指定；账号不存在时退出。验收登录、历史材料数量、抽样原件、识别文本、字段、审计与新任务，确认通过后才按制度处理留存副本。备份与还原均不能恢复未包含在包中的原件。

## 升级与回滚

先在演练机验证新旧版本兼容性、磁盘空间和备份可恢复，再安排业务停机窗口。解压可信新包到不同目录，禁止覆盖 /opt 中的现有程序。

```bash
cd /srv/ocr-release/NEW_VERSION
sudo bash deploy/upgrade.sh
```

顺序为校验文件摘要、在线备份、暂存新程序、停服务、替换程序、启动自动迁移、check。配置和数据保留，选用的 Python 随新包重新检查。旧程序留在 /opt/ocr-workbench.previous-时间-进程号。失败会尝试恢复旧程序并重新启动；失败的新程序也保留用于排查。若启动前备份或暂存失败，不停止原服务。

自动回滚只恢复程序。迁移可能使数据库不兼容旧版，此时立即停服务，保留失败现场，按上一节还原升级前备份，再启动旧程序。不要反复启动不同版本尝试修库。

需要人工回滚时，停服务，将当前程序目录改名留存，把明确对应本次升级的 previous 目录改回 /opt/ocr-workbench；如迁移不兼容再还原对应备份。确认 .python 指向有效解释器，然后启动并 check、执行业务抽查。不要用通配符批量移动 previous 目录。

## 日志与数据保留

```bash
systemctl status ocr-workbench --no-pager
journalctl -u ocr-workbench -n 100 --no-pager
journalctl -u ocr-workbench -f
journalctl -t ocr-backup -n 30
```

应用 stderr 交 journald 管理。按约定，日志不得含识别文本、字段值、图片、密码和 Cookie。日志容量与留存按行内制度配置，避免 system journal 占满数据盘。

原件默认保留 90 天，清理线程每小时检查；软删除超过 7 天的材料原件会清理，页图清理后不再可预览。文本、字段和审计不自动删除。原件过期不会同步删除旧备份中的副本；异机备份、失败升级目录和恢复前数据副本分别按保留制度管理。手工 purge-now 会立即触发清理，应先确认设置和备份。

## 常见故障

| 现象 | 排查与处理 |
|---|---|
| 端口占用 | 用 ss -lntp 查看 8765；核实进程归属后调整配置端口及 nginx upstream，禁止直接杀不明进程 |
| 权限失败 | namei -l 检查目录逐级权限；配置应 root:ocr 0640，数据应 ocr:ocr 0750；不要 chmod 777；检查运行时是否位于受 ProtectHome 限制的路径 |
| SELinux 拒绝 | 用 getenforce、ausearch -m AVC -ts recent 查看；程序和数据用 restorecon -Rv 恢复发行版默认上下文；自定义策略由管理员用 semanage fcontext 持久配置；nginx 代理可能需 setsebool -P httpd_can_network_connect 1，按行内审批使用，不关闭 SELinux |
| 防火墙阻断 | firewalld 可用 firewall-cmd --permanent --add-service=https 后 reload；ufw 可用 ufw allow from APPROVED_SUBNET to any port 443 proto tcp；将 APPROVED_SUBNET 换为批准网段，firewalld 也应使用相应来源限制的 zone/rich rule；直接服务模式对实际端口设置相同来源限制 |
| Python/SQLite 太旧或缺模块 | 离线安装匹配发行版的软件包，或重新打包附带同架构运行时；执行解释器 -c 'import sys,sqlite3; print(sys.version,sqlite3.sqlite_version)' 核实 |
| 运行时 Exec format/动态库错误 | 检查 uname -m、运行时架构、glibc 版本和解释器执行权限，换用兼容构建；不要在服务器联网安装依赖 |
| 模型不通 | 检查配置、内网路由、DNS、端口、模型名、密钥、超时及 mock 标记，运行 manage.py check；勿将密钥复制到工单 |
| 磁盘满 | df -h、df -i 检查空间与 inode；先转存经验证的备份、清理批准的旧程序及日志；禁止删除 ocr.db、-wal、-shm 或当前图片目录；释放空间后 check 并核对任务状态 |
| HTTPS 后不能登录 | 检查客户端确实使用 HTTPS、cookie_secure、代理配置、证书和服务器时间；HTTP 下 Secure Cookie 不会发送 |
| 升级回滚后仍起不来 | 查看迁移日志和备份时间；停服务，恢复对应数据备份，修正所有权，再启动旧程序 |

## 卸载

卸载停止并禁用服务，删除固定程序目录；默认保留配置、数据、本地备份和 ocr 用户。先删除 /etc/cron.d/ocr-workbench，停用对应 nginx 配置并验证 nginx -t，避免残留任务及代理错误。建议从解压包目录执行卸载，避免删除脚本自身目录。

```bash
sudo bash deploy/uninstall.sh
sudo bash deploy/uninstall.sh --purge
```

默认要求输入 UNINSTALL；--purge 还要求输入 PURGE，才删除配置和数据。删除不可逆，确认异机备份可恢复并取得行内授权后使用。previous、failed、next 目录和恢复留存副本不会自动删除，需人工核对；ocr 账号可在确认没有归属文件与定时任务后由管理员删除。
