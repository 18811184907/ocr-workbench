# 接口契约 v2：内网多用户完整系统

v2 取代 v1 中 `/api/ocr/page` 的「浏览器直传、服务器不存」模式。v1 的错误码、上传限制、模拟模式和模型调用方式（`server/ocr_client.py`）继续沿用。前端、后端、部署三方都以本文件为准；需要改契约时先回报 Claude，不要各自改。

## 1. 总体

- 后端：Python 3.8+ 标准库（`http.server.ThreadingHTTPServer`、`sqlite3`、`hashlib`、`secrets`、`threading`），不引第三方包。
- 存储：`data_dir` 目录（Linux 默认 `/var/lib/ocr-workbench`）：
  - `ocr.db`：SQLite，WAL 模式，`foreign_keys=ON`，`busy_timeout=5000`。
  - `images/YYYY/MM/<uuid>.<jpg|png|webp>`：页图原件。
  - `backups/`：备份包。
- 页面：`/` 为作业台；未登录访问任何页面都显示登录界面（同一个单页应用内切换，不另建页面）。
- 所有 JSON 响应：`{ok:true,...}` 或 `{ok:false,error:{code,message,retryable}}`；`message` 为中文。
- 时间：ISO 8601 带时区（服务器本地时区），如 `2026-11-14T15:04:05+08:00`。

## 2. 安全

- 会话：登录成功下发 Cookie `ocr_sid`（随机 32 字节，库里只存 SHA-256），`HttpOnly; SameSite=Strict; Path=/`；`config.cookie_secure=true` 时加 `Secure`（经 HTTPS 反向代理部署时打开）。
- 空闲超时 `session_idle_minutes`（默认 30），绝对时长 12 小时；过期返回 401 `UNAUTHORIZED`。
- 防 CSRF：除 `GET`/`HEAD` 外的所有 `/api/*` 请求必须带请求头 `X-OCR-Request: 1`，否则 403 `CSRF`。
- 密码：PBKDF2-HMAC-SHA256，迭代 200000，16 字节盐，存 `pbkdf2_sha256$迭代$盐hex$哈希hex`；比较用 `hmac.compare_digest`。
- 密码策略：至少 8 位，同时含字母和数字，不能与用户名相同。新建或重置后 `must_change_password=true`，此时除 `/api/auth/*` 外的接口返回 403 `PASSWORD_CHANGE_REQUIRED`。
- 锁定：连续 5 次密码错误锁定 15 分钟，返回 423 `LOCKED`（message 写剩余分钟）。用户名不存在与密码错误返回相同的 401 `BAD_CREDENTIALS`。
- 权限：`operator` 只能读写自己创建的作业与材料，访问他人资源返回 404 `NOT_FOUND`（不暴露存在性）；`admin` 可读全部、管理账号与设置，但不能修改他人的识别文本、字段和核对状态。
- 日志：应用日志（stderr，由 journald 收集）不得包含识别文本、字段值、图片内容、密码、Cookie；只记方法、路径（去掉查询串）、状态码、耗时、用户名。
- 响应头：`X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、`Content-Security-Policy: default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; worker-src 'self' blob:`；`/api/*` 加 `Cache-Control: no-store`。

## 3. 数据模型（SQLite）

```sql
users(id INTEGER PK, username TEXT UNIQUE NOT NULL, display_name TEXT NOT NULL, role TEXT NOT NULL CHECK(role IN('operator','admin')),
      password_hash TEXT NOT NULL, must_change_password INTEGER NOT NULL DEFAULT 1, disabled INTEGER NOT NULL DEFAULT 0,
      failed_count INTEGER NOT NULL DEFAULT 0, locked_until TEXT, created_at TEXT NOT NULL, last_login_at TEXT)
sessions(token_hash TEXT PK, user_id INTEGER NOT NULL REFERENCES users, created_at TEXT, last_seen TEXT, ip TEXT, user_agent TEXT)
batches(id INTEGER PK, user_id INTEGER NOT NULL REFERENCES users, status TEXT NOT NULL CHECK(status IN('open','closed')), created_at TEXT, closed_at TEXT)
documents(id INTEGER PK, batch_id INTEGER NOT NULL REFERENCES batches, user_id INTEGER NOT NULL REFERENCES users, name TEXT NOT NULL,
      category TEXT NOT NULL DEFAULT '未分类', page_count INTEGER NOT NULL, review_status TEXT NOT NULL DEFAULT 'pending' CHECK(review_status IN('pending','reviewed')),
      reviewed_at TEXT, fields_json TEXT NOT NULL DEFAULT '[]', checklist_json TEXT NOT NULL DEFAULT '[]', export_count INTEGER NOT NULL DEFAULT 0,
      version INTEGER NOT NULL DEFAULT 1, created_at TEXT, updated_at TEXT, deleted_at TEXT)
pages(id INTEGER PK, document_id INTEGER NOT NULL REFERENCES documents, page_no INTEGER NOT NULL, image_path TEXT, image_mime TEXT, image_bytes INTEGER,
      image_sha256 TEXT, image_purged_at TEXT, status TEXT NOT NULL CHECK(status IN('waiting','queued','recognizing','done','empty','truncated','failed','cancelled')),
      model_text TEXT, text TEXT, finish_reason TEXT, latency_ms INTEGER, error_code TEXT, error_message TEXT, attempts INTEGER NOT NULL DEFAULT 0,
      version INTEGER NOT NULL DEFAULT 1, updated_at TEXT, UNIQUE(document_id,page_no))
audit_log(id INTEGER PK, time TEXT NOT NULL, user_id INTEGER, username TEXT, ip TEXT, action TEXT NOT NULL, batch_id INTEGER, document_id INTEGER,
      page_no INTEGER, detail_json TEXT NOT NULL DEFAULT '{}')
settings(key TEXT PK, value TEXT NOT NULL)
schema_version(version INTEGER NOT NULL)
```

- 建库与升级：启动时按 `schema_version` 顺序执行迁移，迁移幂等。
- `audit_log` 只追加：代码里不得有 UPDATE/DELETE 该表的语句（测试要断言）。
- `detail_json` 不存识别全文；编辑只存「修改前后字符数、增删行数」，字段修改存字段名与新旧值的前 6 位加 `…`。
- 页状态：`waiting` 已建页未传图；`queued` 已传图待识别；其余同 v1。

### 审计动作 action

`login`、`login_failed`、`logout`、`password_change`、`user_create`、`user_update`、`password_reset`、`settings_update`、`batch_open`、`batch_close`、`document_create`、`page_upload`、`recognize_done`、`recognize_failed`、`retry`、`cancel`、`region_recognize`、`recognize_split`、`text_edit`、`text_restore`、`page_reorder`、`fields_update`、`category_change`、`review_confirm`、`review_reset`、`recognize_request`、`favorite`、`export`、`document_delete`、`view_history_document`、`image_purge`（系统动作，user 为空）、`backup`。

## 4. 接口

所有路径前缀 `/api`。除标注「免登录」外都需要有效会话。分页参数 `page`（1 起）、`page_size`（默认 20，最大 100），分页响应 `{ok,items,total,page,page_size}`。

### 4.1 认证

| 方法 路径 | 请求 | 响应 |
|---|---|---|
| `GET /health`（免登录） | — | `{ok,version,mode:'live'|'mock'}`；不暴露模型地址 |
| `POST /auth/login`（免登录，仍需 X-OCR-Request） | `{username,password}` | `{ok,user}`，`user={id,username,display_name,role,must_change_password}` |
| `POST /auth/logout` | — | `{ok}` |
| `GET /auth/me` | — | `{ok,user,settings:{image_retention_days,session_idle_minutes,limits:{max_image_bytes,max_pages,max_file_bytes}}}` |
| `POST /auth/password` | `{old_password,new_password}` | `{ok}`；成功后其他会话全部失效 |

### 4.2 作业与材料

| 方法 路径 | 说明 |
|---|---|
| `GET /batches/current` | 取当前用户 open 作业（没有则新建并记 `batch_open`），返回 `{ok,batch:{id,status,created_at},documents:[DocumentSummary]}` |
| `POST /batches/{id}/close` | 结束作业。仍有 `queued/recognizing` 页时返回 409 `BUSY_BATCH`，加 `{force:true}` 则先取消再结束。返回 `{ok,summary:{total,reviewed,pending,needs,exported}}` |
| `POST /documents` | `{name,category?,page_count}` → 在当前 open 作业下建材料与 `waiting` 页，返回 `{ok,document:DocumentDetail}`。`page_count` 超 `max_pages` 返回 413 `TOO_LARGE` |
| `PUT /documents/{id}/pages/{n}/image` | 请求体为原始图片字节，`Content-Type` 为 `image/jpeg|png|webp`，大小超限 413。校验魔数与类型一致，存盘，页状态改 `queued` 并入识别队列。返回 `{ok,page:PageDetail}` |
| `GET /documents/{id}` | `{ok,document:DocumentDetail}` |
| `GET /pages/{page_id}/image` | 返回图片字节，`Cache-Control: private, no-store`。已清理返回 410 `IMAGE_PURGED` |
| `PUT /documents/{id}` | `{version, name?, category?, fields?, checklist?}`；version 不符返回 409 `CONFLICT`（附最新 document）。改类别记 `category_change`，改字段记 `fields_update`。返回新 DocumentDetail |
| `PUT /documents/{id}/pages/{n}/text` | `{version,text}` 保存人工修改；若材料已核对则自动退回 `pending` 并记 `review_reset`。409 同上 |
| `POST /documents/{id}/pages/{n}/restore` | 文本恢复为 `model_text` |
| `POST /documents/{id}/pages/{n}/retry` | 仅 `failed/truncated/empty/cancelled` 可重试，重新入队 |
| `POST /documents/{id}/cancel` | 取消该材料所有 `waiting` 与 `queued` 页（改为 `cancelled`；之后对 `cancelled` 页上传图片返回 409 `CONFLICT`，需先 retry）（进行中的页完成后丢弃结果、状态记 `cancelled`） |
| `POST /documents/{id}/pages/{n}/region` | `{image:dataURL}` 同步识别局部图片，返回 `{ok,text,latency_ms}`；不改页文本（由前端决定追加/替换后调保存接口），记 `region_recognize` |
| `POST /documents/{id}/review` | `{version, acknowledged_warnings:bool}`；存在失败/截断/未完成页返回 409 `NOT_READY`。成功记 `review_confirm` |
| `POST /documents/{id}/export` | `{format:'txt'|'md'|'json'|'fields'|'tables', masked:bool}` 只做登记（文件由前端生成），`export_count+1`，记 `export` |
| `PUT /documents/{id}/order` | `{version, page_ids:[...]}` 调整页序：`page_ids` 必须恰好是该材料全部页 id 的一个排列，否则 400；按新顺序重写 `page_no`（1 起），version+1，记 `page_reorder`；材料已核对则退回 pending 并记 `review_reset`。返回新 DocumentDetail |
| `DELETE /documents/{id}` | 软删除（`deleted_at`），取消排队页，记 `document_delete`。原件由清理任务删除 |
| `GET /documents` | 历史查询：`q`（名称模糊）、`category`、`review_status`、`recognition`（`done|needs|running`）、`from`、`to`（创建日期）、`user_id`（仅 admin）、分页。返回 `items:[DocumentSummary]`（含 `username`、`display_name`、`batch_status`）。按创建时间倒序 |

```text
DocumentSummary = {id,batch_id,name,category,page_count,review_status,recognition:'running'|'done'|'needs',
                   pages_done,pages_failed,export_count,created_at,updated_at,version,image_purged:bool,editable:bool}
DocumentDetail  = DocumentSummary + {fields,checklist,pages:[PageDetail]}
PageDetail      = {id,page_no,status,text,model_text,model_text_changed:bool,finish_reason,latency_ms,error_code,error_message,
                   attempts,version,image_url:'/api/pages/{id}/image'|null,image_purged:bool}
```

- `editable`：材料属于当前用户、所在作业 open、未删除时为 true；历史中已结束作业的材料只读。管理员查看他人材料时 `editable=false`，并记 `view_history_document`。
- `recognition`：有 `queued/recognizing/waiting` 为 running；否则有 `failed/truncated/empty/cancelled` 为 needs；否则 done。
- 前端轮询：当前作业存在 running 材料时，每 1.5 秒 `GET /batches/current`（或单份 `GET /documents/{id}`）；无 running 时停止轮询。

### 4.3 识别队列（服务器内）

- 内存队列 + 工作线程 `OCR_MAX_CONCURRENCY` 个（默认 2），按入队顺序。服务启动时把 `recognizing` 页重置为 `queued` 并重新入队。
- 单页识别：读图片 → 转 dataURL → 沿用 `ocr_client` 调模型（重试次数 `OCR_RETRIES`）→ 写 `model_text`、`text`（若用户尚未修改过该页）、状态、耗时，记 `recognize_done/failed`。
- 模拟模式：文件名规则同 v1（`fail`/`long`/`blank`），用于无模型时联调。

### 4.4 管理员（role=admin，否则 403 `FORBIDDEN`）

| 方法 路径 | 说明 |
|---|---|
| `GET /admin/users` | 列表（不含密码哈希） |
| `POST /admin/users` | `{username,display_name,role}` → 生成 12 位临时密码，仅在本次响应返回一次 `{ok,user,temporary_password}` |
| `PUT /admin/users/{id}` | `{display_name?,role?,disabled?}`；禁用后其会话立即失效；不能禁用或降级最后一个启用的管理员（409 `LAST_ADMIN`） |
| `POST /admin/users/{id}/reset-password` | 返回新临时密码，解除锁定，其会话失效 |
| `GET /admin/audit` | 过滤 `user_id`、`action`、`from`、`to`、`document_id`，分页，倒序 |
| `GET /admin/audit/export` | 同过滤条件，返回 CSV（UTF-8 BOM，公式注入防护），记 `export` |
| `GET /admin/settings` / `PUT /admin/settings` | 运行参数（模型、页图、配额、账号与保留），详见第 7 节修订 7；另有 `POST /admin/settings/test-model` 测试模型连接 |
| `GET /admin/stats` | `{users,documents_total,documents_today,pages_today,queue_depth,recognizing,failed_today,disk:{db_bytes,images_bytes,free_bytes},model:{mode,model,upstream_configured,last_ok_at,last_error}}` |

## 5. 清理与备份

- 清理线程每小时执行：删除 `created_at` 早于 `image_retention_days` 天的页图文件，以及软删除超过 7 天的材料页图；置 `image_purged_at`，`image_path` 置空；每次执行汇总记一条 `image_purge`（detail 含删除数量）。文本、字段、审计不删除。
- 命令行 `python3 server/manage.py <子命令> --config <路径>`：
  - `init`：建库迁移；若无管理员，交互式或 `--admin-username` + `--password-stdin` 创建首个管理员（`must_change_password=false`）。
  - `create-user --username --display-name --role`：输出临时密码。
  - `reset-password --username`：输出临时密码并解锁。
  - `backup [--out 目录]`：用 `sqlite3` 在线备份 API 导出库，连同 `images/` 打包为 `ocr-backup-YYYYmmdd-HHMMSS.tar.gz`，记 `backup`；`--keep N` 只保留最近 N 份。
  - `restore <备份包>`：要求服务已停止（检测 pid/端口），恢复前把现有数据目录改名留存。
  - `purge-now`：立即执行一次清理。
  - `check`：检查配置、数据目录权限、磁盘空间、模型连通性（模拟模式跳过），逐项输出「通过/失败 + 原因」，失败时退出码非 0。
- 配置文件（JSON，默认 `/etc/ocr-workbench/config.json`，权限 0640）：沿用 v1 键（`api_url`、`api_key`、`model`、`prompt`、`max_tokens`、`timeout`、`max_concurrency`、`retries`、上传限制），新增 `host`（默认 `127.0.0.1`）、`port`（默认 8765）、`data_dir`、`cookie_secure`（默认 false）、`trusted_proxy`（默认 false；为 true 时用 `X-Forwarded-For` 首个地址作为审计 IP）、`mock`（默认 false）。环境变量 `OCR_*` 可覆盖同名键。

## 6. 前端行为要点

- 作业台布局与连续滚动（修订 15 补充）：整份核对及异常重试位于标题工具区，提示位于材料信息行；原件导航及缩放悬浮于原件区底部，文本编辑及原文工具位于结果工具区，字数、模型与保存状态位于页状态行，不再设置底部横栏。原件按页序连续排列并延迟加载，以已知页图比例占位；滚动时按可见面积更新当前页、缩略图和右侧文本，切页前等待编辑保存。页码输入回车跳转、越界取边界，翻页及缩略图点击平滑滚动至目标页；缩放作用于整列并保持当前页可见。定位仅使用该页模型坐标，在对应页图绘框；手机沿用单栏切换，工具条与标题按钮可换行。
- 启动先 `GET /auth/me`：401 → 登录界面；`must_change_password` → 强制改密界面；成功 → 作业台。任何请求遇 401 弹出登录框，登录成功后重试原请求，不丢未保存的编辑。
- 导入：前端仍用 pdf.js 把 PDF 渲染成页图（与 v1 相同的分辨率策略），先 `POST /documents` 建材料，再逐页 `PUT .../image` 上传（并发 2），上传进度显示在队列卡片上。
- 编辑自动保存：停止输入 800 ms 后 `PUT .../text`，状态显示「保存中 / 已保存 / 保存失败（重试）/ 冲突（查看最新）」；字段与清单同理调 `PUT /documents/{id}`。
- 导出仍在前端生成（复用 `results.js`、`fields.js`），生成后调 `POST /documents/{id}/export` 登记。
- 「结束作业」改为 `POST /batches/{id}/close`，数据保留在服务器；随后自动打开新作业。去掉「材料仅保存在本页内存」提示，改为「数据保存在服务器，原件保留 N 天」。
- 新增视图：历史（查询表 + 只读详情，可导出）、管理（账号、审计、设置、运行状态，仅管理员可见）。

## 7. 修订记录

- 2026-11-13 修订 1：`PageDetail` 增加 `model_text`（模型原文，用于修改对照与恢复原文，刷新后仍可用）；新增 `PUT /documents/{id}/order` 调整页序与审计动作 `page_reorder`。
- 2026-11-13 修订 2：取消接口同时取消 `waiting` 页，避免未上传完的材料一直处于识别中；对已取消页上传返回 409。
- 2026-11-14 修订 3（安全与衔接审查后）：
  - **版本号**：`documents.version` 只在材料级属性（name、category、fields、checklist、review_status、页序）变化时递增；页上传、页文本保存、识别完成、重试只递增 `pages.version`。
  - **核对放行**：`POST /documents/{id}/review` 中，`empty`、`truncated` 页在 `acknowledged_warnings=true` 且该页 `text` 非空（去空白后）时视为可核对；`failed`、`cancelled`、`waiting`、`queued`、`recognizing` 仍返回 409 `NOT_READY`。
  - **健康检查**：`GET /health` 只返回 `{ok,version,mode}`，`version` 读项目根 `VERSION` 文件。
  - **审计**：`view_history_document` 仅在管理员查看他人材料（含 `GET /pages/{id}/image`）时记录，同一会话同一材料 10 分钟内只记一次。
  - **配额**（可在配置中调整）：每个 open 作业最多 `max_documents_per_batch`=200 份、`max_pages_per_batch`=2000 页，超出 413 `QUOTA_EXCEEDED`；数据目录剩余空间低于 `min_free_disk_mb`=1024 时上传返回 507 `DISK_FULL`。
  - **输入上限**：`fields` 最多 200 项、`checklist` 最多 50 项、字段 key/label 最长 64、value 最长 2000，材料级 JSON 请求体最大 256 KB，超出 400；未登录请求体最大 4 KB。
  - **局部识别**：每个用户同时最多 1 个 region 请求（第二个返回 429 `BUSY`），region 与队列使用各自的并发上限（region 总并发 `max_region_concurrency`=1），上游错误只返回固定中文提示。
  - **登录节流**：同一 IP 每分钟最多 20 次失败登录，超出 429 `TOO_MANY_ATTEMPTS`；锁定分支也执行一次哈希以消除时序差；改密时新密码不得与旧密码相同，旧密码错误计入失败次数。
- 2026-11-14 修订 4：备份、恢复、清理执行期间，上传与重试返回 429 `BUSY`（`retryable=true`，message「系统维护中，请稍后重试」），前端按可重试错误处理；维护锁心跳（每 60 秒更新）超过 10 分钟未更新或持锁进程不存在时视为残留并自动清除（修订 6 调整）；`/admin/stats` 的 `model.last_error` 为 `{code,time}`。
- 2026-11-14 修订 5：`checklist` 为已勾选核对要点名称的字符串数组（如 `["户名","账号"]`），每项最长 64 字、最多 50 项；`fields` 每项为对象，可含 `key,label,type,value,page,source,status,message`。
- 2026-11-14 修订 6：维护锁改为心跳判定残留；已登录请求默认读体上限 64 KB（图片上传与局部识别除外，材料级 JSON 256 KB）；登录失败节流按 IPv6 /64 归并。
- 2026-11-14 修订 7（运行参数改由管理员在界面配置，保存即生效，无需改配置文件或重启）：
  - **取值顺序**：环境变量 `OCR_*` > 管理界面保存值（`settings` 表）> 配置文件 > 内置默认。被环境变量锁定的项在界面只读，`source='env'`。配置文件只保留启动与网络安全项：`host`、`port`、`data_dir`、`cookie_secure`、`trusted_proxy`、`mock`、`max_connections`、`body_timeout_seconds`、`header_timeout_seconds`、`service_user`，这些不进界面。
  - **可配置项**（`GET /admin/settings` 返回 `{ok,settings:{items:[Item],mode,upstream_configured}}`，`Item={key,group,label,type,value,default,min?,max?,unit?,source:'ui'|'file'|'default'|'env',editable:bool}`）：
    - 模型（group=`model`）：`api_url`（仅 http/https，最长 500）、`model`（1–100 字）、`api_key`（只写，见下）、`prompt`（1–500 字，默认 `OCR:`）、`max_tokens`（256–32768，默认 4096）、`timeout_seconds`（10–1800，默认 180）、`upstream_retries`（0–5，默认 1；2026-12-03 起对 429、500、502、503、504 都重试，按 1、2、4 秒指数退避，最长 8 秒，响应带秒数形式的 Retry-After 时按其等待，最长 30 秒）、`max_concurrency`（1–128，默认 2；2026-12-03 上限由 16 改为 128）、`max_region_concurrency`（1–8，默认 1）。
    - 页图（group=`image`）：`pdf_long_edge`（1000–4000 像素，默认 2000，PDF 页渲染后长边）、`image_long_edge`（1000–4096，默认 2560，图片缩放后长边）、`max_image_bytes`（1–50 MB，默认 15 MB）、`max_file_bytes`（1–500 MB，默认 300 MB）、`max_pages`（1–2000，默认 500）。
    - 配额（group=`quota`）：`max_documents_per_batch`（1–5000）、`max_pages_per_batch`（1–50000）、`min_free_disk_mb`（100–1048576）。
    - 账号与保留（group=`account`）：`image_retention_days`、`session_idle_minutes`（范围同前）、`password_min_length`（6–64，默认 8）、`password_require_mix`（布尔，默认 true，要求同时含字母和数字）。
  - **`PUT /admin/settings`**：`{values:{key:value,...}, reset:[key,...]}`，可只传改动项；`reset` 中的项删除界面保存值、回落到配置文件或默认值。任一项类型或范围不符整体 400（`error.details.key` 指出首个出错项），不部分生效；改 `source='env'` 的项返回 400。保存后立即生效：新请求、新入队页、新会话按新值执行；正在调用模型的页沿用旧值。`max_concurrency` 下调时不打断进行中的页，只限制新开始的页数。
  - **`api_key`**：GET 只返回 `{value:null, configured:bool}`，从不回显密钥；PUT 传非空字符串为更新，`reset` 为清除并回落到配置文件。日志、审计、错误信息不得出现密钥。
  - **测试连接** `POST /admin/settings/test-model`：请求体可带未保存的 `values`（与当前生效值合并后测试，不保存），用一张 1×1 PNG 和 `max_tokens=1`、超时不超过 10 秒调用模型，返回 `{ok:true,result:{passed:bool,code?,latency_ms}}`；同一时间最多 1 个测试请求，否则 429 `BUSY`；模拟模式直接返回 passed=true。记审计 `settings_test_model`（detail 只含 passed、code）。
  - **审计** `settings_update`：detail 为 `{changes:[{key,old,new}],reset:[key]}`，`api_key` 的 old/new 一律写 `"***"`。
  - **前端获取**：`GET /auth/me` 的 `settings.limits` 增加 `pdf_long_edge`、`image_long_edge`，并含 `password_min_length`、`password_require_mix`；前端渲染与改密校验按这些值执行，不再写死。
  - 改密、建号、`manage.py` 设密码统一按当前生效的密码策略校验。
- 2026-11-18 修订 8（界面按交互原型 `design/prototype/` 重做，后端配套调整；本修订与前文冲突处以本修订为准）：
  - **收藏**：新表 `favorites(user_id INTEGER NOT NULL REFERENCES users, document_id INTEGER NOT NULL REFERENCES documents, created_at TEXT, PRIMARY KEY(user_id,document_id))`，`schema_version` 升到 2（v1 库启动时自动迁移，迁移在一个事务内完成）。收藏按人记录，管理员收藏他人材料不影响材料所有人。
    - `PUT /documents/{id}/favorite`：`{favorite:bool}` → `{ok,favorite}`。能查看该材料的用户均可调用；不检查、不递增 `version`；记审计 `favorite`（detail `{favorite}`）。
  - **DocumentSummary 新增**：`favorite:bool`（当前用户）、`kind:'pdf'|'image'`（按 `name` 扩展名 `.pdf` 判定，大小写不敏感）。`recognition` 增加取值 `waiting`：材料无页或全部页为 `waiting` 时为 `waiting`；否则有 `waiting/queued/recognizing` 页为 `running`；否则有 `failed/truncated/empty/cancelled` 页为 `needs`；否则 `done`。界面对应名称：`waiting` 待识别、`running` 识别中、`needs` 需处理、`done` 识别完成。
  - **`GET /documents` 新增参数**：`mine=1`（只看自己的，管理员也生效）、`favorite=1`（只看当前用户收藏的）、`kind=pdf|image`、`recognition` 接受 `waiting`、`order=asc|desc`（按创建时间，默认 desc）。非法取值 400。
  - **可编辑条件**：`editable` 改为「当前用户是所有人且材料未删除」，不再要求作业为 open。作业（batch）在界面上不再出现：材料仍挂在当前用户的 open 作业下，界面不调用结束作业接口（接口保留）。
  - **配额改为按人按日**：`max_documents_per_batch`、`max_pages_per_batch` 两个键名不变，含义改为「同一用户在服务器本地日历日内新建的材料数和页数上限」（不含已删除材料），界面标签改为「每人每日材料数上限」「每人每日页数上限」，超出仍返回 413 `QUOTA_EXCEEDED`。
  - **重新识别**：
    - `POST /documents/{id}/pages/{n}/retry` 放宽：`done` 页在 `text` 与 `model_text` 相同时也可重试；`done` 页有人工修改返回 409 `MANUAL_EDIT`（message「本页含人工修改，请先恢复模型原文或导出后再重新识别」）。原件已清理返回 410 `IMAGE_PURGED`。
    - 新增 `POST /documents/{id}/recognize`（目标页中有尚未上传原件的页返回 400，什么都不改）：`{scope:'all'|'abnormal'}`。`all` 指全部页，`abnormal` 指 `failed/truncated/empty/cancelled` 页。目标页中有任何一页含人工修改则整体返回 409 `MANUAL_EDIT`（`error.details.pages` 为页码数组），什么都不改；有 `queued/recognizing` 页返回 409 `BUSY_DOCUMENT`；没有目标页返回 400；有原件已清理的目标页返回 410 `IMAGE_PURGED`。成功则目标页全部改 `queued` 入队，返回 `{ok,document:DocumentDetail}`，记一条审计 `recognize_request`（detail `{scope,pages:[页码]}`）。
    - 任何重新识别（单页或整份）若材料已核对，自动退回 `pending` 并记 `review_reset`。
  - **核对放行**：沿用修订 3。界面在存在 `empty/truncated` 页（文本非空）时先弹窗列出这些页，使用者确认后才以 `acknowledged_warnings=true` 提交。
  - **默认值调整**：`max_file_bytes` 默认 30 MB，`max_pages` 默认 30（原型值，管理员可改）。2026-12-03 起默认改为 300 MB、500 页，`max_pages` 上限由 1000 改为 2000，以容纳长合同。加密 PDF 由前端拒绝，提示「PDF 已加密，请先解除密码保护」。
  - **导出**：界面只提供 `txt`、`json` 两种，仍在前端生成后调 `POST /documents/{id}/export` 登记，`masked=false`。
  - **界面不再使用的接口**（保留，不删）：结束作业、局部识别、调整页序、字段与核对清单更新、取消识别。
  - **模型地址**：`api_url` 允许保存为空字符串（未配置），此时识别返回 503 `NOT_CONFIGURED`。
  - **示例材料**：首页五类示例仅在前端本地演示，不调用任何材料接口，不进入历史与审计。
- 2026-11-18 修订 9（模型配置：管理员可登记任意多个模型、选定当前使用的一个；本修订与前文冲突处以本修订为准）：
  - **数据**：新表 `model_profiles(id INTEGER PK, name TEXT UNIQUE NOT NULL, protocol TEXT NOT NULL CHECK(protocol IN('openai','anthropic')), base_url TEXT NOT NULL, api_key TEXT NOT NULL DEFAULT '', model TEXT NOT NULL, prompt TEXT NOT NULL, max_tokens INTEGER NOT NULL, temperature REAL, extra_headers_json TEXT NOT NULL DEFAULT '{}', extra_body_json TEXT NOT NULL DEFAULT '{}', created_at TEXT, updated_at TEXT)`；`pages` 增加列 `model_label TEXT`（识别该页时所用模型的「名称 · 模型」）。`schema_version` 升到 3，v2 库启动时在一个事务内迁移；`manage.py restore` 接受 v1–v3 备份。当前使用的模型存 `settings` 表键 `active_model_id`（不在运行参数列表中出现），缺省为 0。
  - **内置模型 id=0「默认模型」**：不入 `model_profiles` 表，取值就是运行参数里的 `api_url`、`api_key`、`model`、`prompt`、`max_tokens`（沿用修订 7 的取值顺序与环境变量锁定），协议固定 `openai`，`api_url` 原样作为调用地址（不补路径，保证已部署环境行为不变）。不可删除；编辑它等于改这几项运行参数。
  - **ModelProfile**（接口返回）：`{id,name,builtin:bool,protocol,base_url,endpoint,model,prompt,max_tokens,temperature:number|null,extra_header_names:[str],extra_body:object,key_configured:bool,locked:[字段名],external:bool,active:bool,updated_at}`。`api_key` 与附加请求头的值从不返回。`locked` 只对 id=0 有意义，列出被环境变量锁定的字段。`external` 为 true 表示地址不是本机或内网（主机为 IP 时按 `ipaddress` 的 loopback/private/link-local 判定；主机名为 `localhost`、不含点、或以 `.local`/`.internal`/`.lan` 结尾视为内网；其余主机名视为外部）。
  - **调用地址 endpoint**：`openai` 协议：`base_url` 去掉末尾 `/` 后，若以 `/chat/completions` 结尾原样使用，否则追加 `/chat/completions`。`anthropic` 协议：以 `/messages` 结尾原样使用；以 `/v1` 结尾追加 `/messages`；否则追加 `/v1/messages`。id=0 例外，见上。
  - **请求格式**：
    - `openai`：`POST endpoint`，头 `Authorization: Bearer <key>`（key 为空不发），体 `{model,max_tokens,temperature?,stream:false,messages:[{role:'user',content:[{type:'image_url',image_url:{url:dataURL}},{type:'text',text:prompt}]}]}`；`temperature` 为 null 时不发该字段。响应取 `choices[0].message.content`（字符串；若为数组则拼接其中 `type='text'` 的 `text`），`finish_reason`，`usage.prompt_tokens/completion_tokens`。
    - `anthropic`：`POST endpoint`，头 `x-api-key: <key>`、`anthropic-version: 2023-06-01`，体 `{model,max_tokens,temperature?,messages:[{role:'user',content:[{type:'image',source:{type:'base64',media_type,data}},{type:'text',text:prompt}]}]}`。响应拼接 `content` 中 `type='text'` 的 `text`；`stop_reason='max_tokens'` 映射为 finish `length`，其余映射为 `stop`；`usage.input_tokens/output_tokens` 映射为 prompt/completion tokens。
    - `extra_headers` 合并进请求头（覆盖同名头）；`extra_body` 浅合并进请求体，值为 null 的键表示从请求体删除该键（例如 `{"max_tokens":null,"max_completion_tokens":4096}`）。
  - **校验**（不符 400 `BAD_REQUEST`，`error.details.field` 指出字段）：`name` 1–50 字且唯一（重名 409 `DUPLICATE_NAME`）；`base_url` 仅 http/https、不含用户名密码、最长 500；`model` 1–100；`prompt` 1–2000；`max_tokens` 16–65536；`temperature` null 或 0–2；`extra_headers` 为字符串到字符串的对象，最多 20 项，头名为 token 字符，不得是 `Host`、`Content-Length`、`Transfer-Encoding`、`Connection`，值不含控制字符、最长 4096；`extra_body` 为对象，序列化后不超过 8 KB，不得含 `messages` 键。
  - **接口**（均需 admin）：
    - `GET /admin/models` → `{ok,active_id,items:[ModelProfile]}`，id=0 排第一，其余按 id。
    - `POST /admin/models`：`{name,protocol,base_url,model,api_key?,prompt?,max_tokens?,temperature?,extra_headers?,extra_body?}`；`prompt` 缺省为「逐字转写图片中的全部文字，保持原文的段落、顺序和用词，不要总结、不要改写、不要合并或省略重复内容，不要把段落整理成表格；只有原图本身是表格时才输出 Markdown 表格。不要添加任何解释。」，`max_tokens` 缺省 4096，`temperature` 缺省 0。→ `{ok,model:ModelProfile}`，审计 `model_create`。
    - `PUT /admin/models/{id}`：同上字段，可只传改动项；`api_key` 不传为保持、传非空为更新、传空字符串为清除；`extra_headers` 不传为保持、传对象为整体替换。id=0 只接受 `api_url`（即 base_url，字段名仍用 `base_url`）、`api_key`、`model`、`prompt`、`max_tokens`，改被环境变量锁定的字段返回 400；其他字段返回 400。→ `{ok,model}`，审计 `model_update`。
    - `DELETE /admin/models/{id}`：id=0 返回 400；当前使用中的返回 409 `MODEL_IN_USE`。→ `{ok}`，审计 `model_delete`。
    - `PUT /admin/models/active`：`{id}` → `{ok,active_id}`，id 不存在 404，审计 `model_activate`。立即生效：之后开始识别的页用新模型，正在调用的页沿用旧值。
    - `POST /admin/models/test`：`{id?, values?}`。`id` 给定时以该模型已存值为底、用 `values`（字段同 POST）覆盖后测试；`values.api_key` 为空或不传时沿用已存密钥。不给 `id` 时只用 `values`（新增前测试）。不保存任何东西。用服务端内置的一张约 200×60、含文字「OCR 2026」的 PNG，`max_tokens=64`、超时不超过 15 秒、不重试，**模拟模式下也真实调用**所填地址。→ `{ok:true,result:{passed:bool,latency_ms,endpoint,code?,http_status?,upstream_message?,sample_text?}}`：`upstream_message` 为上游错误响应体中 `error.message` 或 `message` 字段（取不到则取响应体前 300 字），去除密钥后截断到 300 字；`sample_text` 为识别结果前 200 字。同一时间最多 1 个测试，否则 429 `BUSY`。审计 `model_test`（detail 只含 id、passed、code、http_status）。
    - 原 `POST /admin/settings/test-model` 保留，改为测试当前使用的模型。
  - **审计**：新增动作 `model_create`、`model_update`、`model_delete`、`model_activate`、`model_test`。detail 含 id、name 与改动的字段名；`api_key` 与附加请求头的值一律不写。
  - **识别**：队列取当前使用模型的配置调用，`timeout_seconds`、`upstream_retries`、`max_concurrency` 仍为全局运行参数。识别完成或失败时把该页 `model_label` 写成「名称 · 模型」（id=0 名称为「默认模型」）。模拟模式仍不调用模型，`model_label` 写「模拟模式」。
  - **对外字段**：PageDTO 增加 `model_label`。`GET /auth/me` 的 `settings` 增加 `model_label`（当前使用模型的「名称 · 模型」，模拟模式为「模拟模式」；不含地址）。`/admin/stats` 的 `model` 增加 `active_id`、`name`、`protocol`、`external`。
  - **界面**：设置页新增第一个页签「模型配置」：模型列表、新增、编辑、测试连接、设为当前使用、删除；新增时可选常用服务商预设（只是填表，所有字段可改）。外部地址显示提示「材料图片会发送到该外部服务」，设为当前使用前弹窗确认。运行参数页签不再显示 `api_url`、`api_key`、`model`、`prompt`、`max_tokens`（改到「默认模型」中编辑）。首页模型标识与导出的「来源」改用 `model_label`，不再写死。
- 2026-11-20 修订 10（数据库可切换 MySQL；本修订与前文冲突处以本修订为准）：
  - **后端选择**：配置项 `db_backend`，取值 `sqlite`（默认）或 `mysql`。表结构、字段含义和全部接口行为两种后端一致；第 3 节的 SQLite 建表语句仍是字段定义的依据，MySQL 版本见 `server/db.py` 的 `MYSQL_SCHEMA`（文本列改 VARCHAR/MEDIUMTEXT，`settings.key` 列名加反引号，「每人一个 open 作业」改用生成列 `open_user_id` 加唯一索引）。MySQL 首次连接直接建到 `schema_version` 3。
  - **MySQL 连接配置**：`mysql_host`（默认 127.0.0.1）、`mysql_port`（3306）、`mysql_user`、`mysql_password`、`mysql_database`、`mysql_ssl`（默认 true，使用 TLS）、`mysql_ssl_ca`（为空时不校验证书，填写后校验证书与主机名）。`db_backend=mysql` 时 `mysql_user`、`mysql_database` 必填。环境变量 `OCR_MYSQL_*` 覆盖同名项。密码不出现在日志、报错、`/health`、设置接口中。要求 MySQL 8.0.16 及以上，字符集 utf8mb4。
  - **`GET /health`**：返回 `{ok,version,db:'sqlite'|'mysql',mode}`。设置页「运行状态」显示数据库类型。
  - **运行参数变更检测**：改为 `settings` 表键 `_rev`（整数字符串），每次写运行参数或切换当前模型时在同一事务内加一；读取方比较 `_rev` 判断是否需要重新加载。`_rev` 不在运行参数列表中出现。
  - **`manage.py`**：
    - `init`、`create-user`、`reset-password`、`purge-now` 两种后端均可用。
    - `check`：MySQL 模式检查连接、`SELECT 1`、表齐全、schema 版本，只读，不自动建表。
    - `backup`：MySQL 模式打包 `images/`，并用 `mysqldump`（PATH 或配置项 `mysqldump_path`）导出为归档内 `mysql.sql`，密码经环境变量 `MYSQL_PWD` 传递；找不到或导出失败时仍打包图片，以非零退出码结束并提示数据库部分未备份。
    - `restore`：MySQL 模式只恢复图片；归档含 `mysql.sql` 时提示由 DBA 用 mysql 客户端导入，不自动导入。
    - 新增 `migrate-to-mysql --from <SQLite 数据目录>`：要求 `db_backend=mysql`、服务已停止、源库 schema 为 3（低版本先自动升级）、目标库业务表为空；按外键顺序逐表复制并保留 id，按 500 行或约 4 MB 分批，完成后逐表核对行数（不一致则非零退出），把各表 AUTO_INCREMENT 调到 `MAX(id)+1`；源与目标数据目录不同时复制图片。
- 2026-11-22 修订 11（识别结果后处理；本修订与前文冲突处以本修订为准）：
  - **接近输出上限**：整页识别继续将 `finish_reason='length'` 记为 `truncated`；否则，若 `usage.completion_tokens` 为数值且 `>= 0.85 × max_tokens`，非空结果的页状态记为 `truncated`，`finish_reason` 新增值 `near_limit`。阈值为模块常量 `server.queue_worker.NEAR_LIMIT_RATIO=0.85`，使用本次识别调用的配置快照。Anthropic 的 `output_tokens` 沿用修订 9 映射为 `completion_tokens`。usage 未提供或计数无效时不增加截断判断；模拟模式行为不变。局部识别仍不判断截断。
  - **格式修正**：非模拟的整页和局部识别结果统一调用一次 `server.tidy.tidy(text)`，只改格式，不改文字。规则如下：
    - 整段仅由一对代码块标记包裹，开头为三个反引号及可选语言标记 `markdown`、`md`、`text`，结尾为三个反引号时，去掉这对标记；正文中间的代码块保留，代码块内部不做表格拼接。
    - 首个非空行去除首尾空格等字符后长度不超过 30 字、以中文或英文冒号结尾，包含「以下是」「如下」「识别结果」任一项，并且包含「识别」「图片」「图中」「图像」「提取」任一项时，删除该引导语行；「具体要求如下：」这类正文行保留。
    - Markdown 表格由表头及分隔行（每列至少三个短横线，可带对齐冒号）确认。表格后至多隔一行空行、含竖线的文本，按竖线拆分并去掉首尾空单元格后，若列数等于表头列数，则补齐首尾竖线、接回表格并删除中间空行；列数不符或缺少分隔行时不拼接。
    - 每行去掉行尾空格、制表符等字符（含 Markdown 两空格硬换行），连续三个及以上换行压成两个，去掉全文首尾空格、制表符和换行等字符。不做繁简转换、不改标点、不合并段落。空输入或全由空格、制表符和换行等字符组成的输入返回空字符串，修正后为空的整页结果记为 `empty`。
  - **默认并发**：`max_concurrency` 默认值由 2 改为 4（实测见 `qa/bench/report.md`），取值范围不变，管理员仍可在设置页调整。
  - **写入**：整页结果先完成格式修正，再按原有写入规则保存到 `model_text` 和 `text`；已有人工修改的 `text` 保留。`model_text` 为修正后文本，不另存模型原样输出。

- 2026-11-23 修订 12：截断页自动切片重识别（与此前修订冲突时以本修订为准）。
  - **新接口**：`POST /documents/{id}/pages/{n}/split`，请求 `{strips:[dataURL,...],version:int}`，返回 `{ok,page:PageDetail}`。权限、材料与页存在性校验同 `region`；经办人及管理员仅可修改自己的可编辑材料。每次须提供 2–4 张切片，各张按 `region` 校验类型、魔数、Base64 和 `max_image_bytes`。段数越界返回 400 `BAD_REQUEST`，页版本不符返回 409 `CONFLICT`。允许页状态为 `truncated`（包括 `near_limit`）、`done`、`empty`；其他状态返回 409 `BUSY`。同一页同时仅能执行一次分段识别。
  - **调度与写入**：领取页后置为 `recognizing`，每段使用整页队列的 `max_concurrency` 并发槽和同一配置快照，执行相同的 `recognize` 与格式修正，不占用局部识别槽。全部成功后按原顺序拼接；`model_text` 写入拼接结果，`text` 仅在未被人工修改时同步。任一段失败则保留原状态、文本和原 `finish_reason`，返回对应错误码及固定中文提示，不返回上游原始错误内容；识别期间的人工保存不被旧文本覆盖。
  - **结果状态**：任一段 `finish_reason='length'` 时结果为 `truncated/length`；否则任一段达到修订 11 的接近上限阈值时为 `truncated/near_limit`。其余结果为 `done`，`finish_reason` 新增值 `split`。拼接结果为空时状态为 `empty`。识别成功撤销原有已核对状态，并增加页版本。
  - **拼接规则**：`server.tidy.join_strips(texts)` 为纯函数。普通段落之间用一个空行连接，忽略空段。前段末尾与后段开头同为 Markdown 表格且列数相同时直接续接，中间不留空行；后段带分隔行且表头相同时删除重复表头和分隔行；表头不同时保留该行作为数据行，只删分隔行；无分隔行时保留全部续行。列数不同时作为独立表格保留空行。拼接后整体再过一次 `tidy`。
  - **浏览器切片**：从同源的现有页原图地址加载到 canvas，以整页单通道亮度中位数估计背景，统计每行比背景暗至少 60 的像素数。`OCRCore.splitPoints(rowInk,height,parts)` 返回 `parts-1` 个切点，`rowInk.width` 提供行宽。每个等分目标位置上下总高 15% 的范围内，选墨迹不超过行宽 0.5% 的最长低墨迹连续带中点；没有低墨迹连续带时取墨迹最少的行。切点严格递增，每段高度至少为总高 20%；范围同时受这些高度限制约束。按切点裁图后复用 `encode` 的压缩规则生成 dataURL，不向外部加载图片或脚本。
  - **自动与手动触发**：工作台打开可编辑材料及轮询页状态时，发现 `truncated` 且 `finish_reason!='split'`、本浏览器会话尚未自动尝试的页，排队自动切片重识别，任一时刻最多处理一页。`length` 自动切 3 段，`near_limit` 自动切 2 段；自动失败后本会话不再重复尝试。自动尝试记录使用浏览器会话存储，刷新页面后继续生效；无原图、只读材料与演示样张不自动提交。页卡片显示“分段重识别中”。状态为“可能截断”的页新增“分段重新识别”按钮，经办人和管理员在可编辑材料中可见，每次按 2 段执行，可在任务结束后再次点击。
  - **审计**：成功记录 `recognize_split`，`detail` 仅含 `{strips:段数,status:结果状态}`，不记录图片、识别文本或上游内容。
  - **新增模型默认提示词**：新增模型的默认提示词改为逐字转写版本（`server/model_profiles.py` 的 `DEFAULT_PROMPT`，前端 `DEFAULT_MODEL_PROMPT`），内置默认模型仍为 `OCR:`。

- 2026-11-23 修订 13：识别结果区按区块显示。
  - **区块**：文档解析按页文本顺序显示标题、文本、表格卡片；保留每块 Markdown 原文及字符起止位置。悬停或键盘聚焦显示类型标签、复制与编辑按钮；只读材料不显示编辑入口。编辑跳转现有全文编辑区并选中原文范围。
  - **渲染安全**：每块通过内置 marked 解析，再经 DOMPurify 净化后插入。禁用 `img`、`style`、`iframe`、`form`、`input`、`svg`、`math` 标签及 `style` 属性，链接移除 `href`；不加载外部资源，不允许链接跳转。
  - **表格与复制**：表格在自身容器内横向滚动，字号随正文设置变化。复制表格包含表头和数据行，以制表符分列、换行分行，不包含 Markdown 分隔行；其他区块复制纯文本。
  - **模拟约定**：仅模拟模式下，文件名包含小写 `table` 时返回含表头、两行数据及说明段落的 Markdown 表格。原 `fail`、`blank`、`long` 规则继续生效：`fail` 优先报错，`blank` 返回空文本，`long` 保持截断标记。真实模型分支不变。

- 2026-11-24 修订 14：解析结果与原件双向定位（以下近似定位、匹配回退、精确接口预留、点击选块和像素缓存条目由修订 15 取代；缩放、滚动、手机切栏及高亮清除交互继续沿用）。
  - **近似定位（由修订 15 取代）**：浏览器将页图等比缩至宽不超过 1000 像素，以背景中位亮度减 60 为阈值，在同一像素遍历中生成每行墨迹统计及行优先二维掩码（Uint8Array，1 表示墨迹）。新增 OCRCore.locateLayout(blocks, {rows,mask,width,height})，返回与区块等长的 {left,top,right,bottom,exact:false}，坐标为页宽、页高的 0–1 比例。
    - **切分与分类**：以连通文字部件的中位高度估计字号，递归 XY-cut，先沿横向无墨迹间隔切条，再沿纵向较宽的无墨迹间隔切栏。横向间隔至少约 0.9 个字号高度，纵向间隔至少为 3 个字号高度或页宽 3.5% 中的较大值，递归深度与区域数有上限。按接近区域全宽、全高的连续直线识别网格；多条横竖线构成表格，长线且不成网格的高区域作为图形，其余作为文字。
    - **匹配**：区块去除 Markdown 标记后估算可见文字长度，按文字行宽、行高或网格内文字部件估算区域容量，使用单调动态规划匹配。允许跳过区域、连续多块共享一区域，以及一块跨连续多区域；跳过图形代价较低，跳过文字代价随容量增加。表格类型、标题字号及跨区域空间间隔参与代价，类型不符只加罚。纵向切分节点不超过三栏时尝试栏顺序，总候选上限 24，代价相同保留默认从左到右顺序。
    - **边界与回退**：共享区域内复用行带比例及段首吸附细分；模型将同一印刷行拆成多块时允许共享边界行，块数多于行带时允许复用。框取所配行带或区域实际墨迹外接框，并保留页尺寸 0.4% 的可视边距，坐标限制在 0–1。完整合法的 blockRegions 精确结果优先，其次 locateLayout；二维版面无法分析、全空掩码或输入无效时返回 null，退回 locateBlocks 的整宽行带近似定位。零块返回空数组，零行带不定位。
  - **精确接口预留（由修订 15 取代）**：PageDetail 可选 regions 数组，按阅读顺序与解析区块一一对应，每项为 {bbox:[x0,y0,x1,y1]}。四个坐标均为有限数字、介于 0 与 1，且 x0<x1、y0<y1。完整合法且长度一致时返回 {left,top,right,bottom,exact:true}；任一项非法则整页退回近似定位。当前后端暂不返回该字段，不新增后端接口。
  - **交互**：文档解析模式点击卡片或卡片聚焦后按 Enter，选中对应区块并在原件画框，平滑滚动至框上方留约四分之一视口；复制和编辑按钮不触发定位。近似框为虚线浅色底并标注“近似位置”，精确框为实线。点击原件时按点击点到矩形框的二维像素距离选择区块，框内点优先，距离相同优先前块，并滚入右侧视野。高亮在页图相对定位容器内按百分比绘制，随缩放保持对齐。手机使用现有切栏入口，先切栏后滚动。
  - **缓存清除与异常处理**：按页图地址缓存二维掩码及墨迹行带，切页、重新识别及重新渲染原件时清除。切页、切模式、重新识别、文本保存修改及离开工作台时清除高亮。示例样张、原件清理、未上传、加载失败、无文本、编辑模式不定位；计算失败静默停用该页定位，不弹提示。

- 2026-11-24 修订 15：按每页模型返回的坐标自动启用定位，无管理员开关。
  - **作业台布局补充**：第 6 节新增连续滚动、浮动导航及工具上移的前端行为说明，页图与文本的定位仍使用该页模型坐标；不改变接口。
  - **停用近似定位**：界面不再调用 `imageInk`、`inkBands`、`locateLayout`、`locateBlocks`，不生成或缓存二维像素掩码，不显示近似框及“近似位置”。保留 core 图像估算算法及 qa/locate 工具，供后续研究漏识别提示；切片用 rowInk 保持原有统计行为。
  - **解析规则**：`server.grounding.render(raw) -> (text,regions)`；无 grounding 标签时返回原文及 null，后续沿用已有格式修正。有 `<|ref|>标签<|/ref|><|det|>坐标列表<|/det|>` 时按 ref 段落切分，去掉标签，每段单独 tidy，非空段用一个空行连接。空 image 等段落不产生文字或 region。每段多个框取外接框，坐标除以 999 并裁剪至 0–1。非数字、非有限数字、非四元组、反向或零面积坐标只丢弃该段 region，文字保留；裁剪后零面积同样丢弃。无坐标的前置文字保留，不估算位置。
  - **存储**：schema_version 升至 4；SQLite 与 MySQL 均在 pages 增加可空 `regions TEXT`，存储 JSON 数组 `[{bbox:[x0,y0,x1,y1],start:int,end:int}]`。start/end 是最终 text 中的字符偏移，左闭右开，覆盖该段完整整理后内容；段间空行不在范围内。整页识别成功覆盖 model_text、未被人工修改的 text 与 regions；无有效坐标、空结果、识别失败及清空时 regions 为 NULL。分段识别领取时及成功写入时均置 NULL，切片坐标不作为整页坐标。
  - **PageDetail.regions**：字段始终存在，只有 `text == model_text` 且存储的 regions 为非空数组时返回数组，其余返回 null。人工编辑后定位自然消失，恢复本页后重新显示，无需额外状态。
  - **区块匹配**：`blockRegions(blocks,regions)` 优先选择包含区块起始偏移的 region；无包含项时取字符范围重叠最多的一项，同分取前项。无重叠的区块对应 null，其他区块照常定位；regions 为空、非数组、坐标非法或偏移非法时整页返回 null。有效 region 映射为 `{left,top,right,bottom,exact:true}`。
  - **交互**：仅匹配成功的卡片可点击或按 Enter 定位并显示指针手势。原件画 `.source-highlight.exact` 实线框，点击原件只有落在框内才选中对应区块，框外不选择。无 regions 时卡片和原件点击均不定位。缩放、滚动、手机切栏、切页与切模式清除高亮沿用修订 14。
  - **模拟约定**：仅 mock 模式，文件名含小写 ground 时返回一个标题、一段正文、一张含两行数据的表格和一个空 image 段的 grounding 样例。fail 优先报错，blank 仍为空，long 仍截断；未含 ground 的 table 及普通文件规则不变；同时含 ground 与 table 时使用 grounding 表格样例。
  - **模型预设**：增加“硅基流动 DeepSeek-OCR（带坐标）”，openai 协议，地址 `https://api.siliconflow.cn/v1`，模型 `deepseek-ai/DeepSeek-OCR`，提示词 `<|grounding|>Convert the document to markdown.`，说明“返回每块坐标，可点击解析定位原文”。
- 2026-11-29 修订 16：材料类别与按类选模型（智能分类方案第一期，方案见 docs/plans/2026-11-29-auto-classify.md）。
  - **存储**：schema_version 升至 5；SQLite 与 MySQL 均新增 `categories(id,name UNIQUE,description,model_id NULL,prompt,enabled,sort,created_at,updated_at)`。documents 不改结构，仍以 category 文字关联类别名称。备份、恢复与 SQLite→MySQL 迁移的表清单加入 categories，版本检查改为 5。
  - **管理接口**（仅管理员）：`GET /api/admin/categories` 返回 `{items:[{id,name,description,model_id,model_name,prompt,enabled,sort,updated_at}]}`，按 sort、id 排序；`POST /api/admin/categories` 新建，`PUT /api/admin/categories/{id}` 部分更新，`DELETE /api/admin/categories/{id}` 删除。字段：name 1–50 字（去掉首尾空格，不得为「未分类」「智能识别」），description、prompt 0–2000 字，model_id 为 null（跟随当前启用模型）或已存在的模型 id（0 为默认模型），enabled 布尔，sort 整数。重名返回 409 DUPLICATE_NAME，未知字段或非法值返回 400 BAD_REQUEST 并带 details.field，模型不存在返回 404。审计动作 category_create、category_update、category_delete，detail 记 id、name 与改动字段名。
  - **经办人接口**：`GET /api/categories` 返回启用类别 `{items:[{id,name,description}]}`，供上传时选择。
  - **路由规则**：识别任务和分段识别按材料 category 查找同名且启用的类别；类别指定了模型时用该模型配置，否则用当前启用模型；类别 prompt 非空时替换该模型的提示词。类别不存在、已停用或所指模型已删除时用当前启用模型。删除模型时，指向它的类别 model_id 置为 null。页面 model_label 照常记录实际使用的模型。
  - **界面**：设置页左栏新增「材料类别」，左侧列表、右侧编辑表单。首页上传卡片下方与工作台「上传材料」按钮上方各有一个类别下拉框，两者同步；有启用类别时才显示。选「不指定类别」时沿用按文件类型填写「PDF 文档」或「图片」。

### 2026-11-29 修订 17　首页智能分类与问答确认

**运行参数。** 管理员在「运行参数」的「智能识别」组设置以下值。读取顺序、环境变量锁定、保存和重置规则沿用修订 7。

| 键 | 类型与取值 | 默认值 | 含义 |
| --- | --- | --- | --- |
| `classify_enabled` | 布尔 | true | 开放智能识别入口 |
| `classify_model_id` | 整数 | -1 | -1 跟随当前启用模型，0 使用内置默认模型，正值指定已登记的模型 |
| `classify_threshold` | 整数，50–99 | 80 | 自动路由所需的第一候选概率，单位为百分比 |
| `classify_option_min` | 整数，0–50 | 10 | 确认卡片候选的最低概率，单位为百分比 |
| `classify_timeout` | 整数，5–120 | 15 | 单次分类请求超时秒数 |
| `classify_await_minutes` | 整数，0–1440 | 1（2026-12-07 由 0 改，使用者确认：识别不出交用户判断，用户不判断就归通用） | 从进入待确认起计时，后台每 10 秒检查一次。0 表示一直等待，正值为转入通用识别前的等待分钟数 |

**上传与入队。** `GET /api/auth/me` 的 `settings` 增加 `classify_enabled`、`classify_threshold`。开关开启且有启用类别时，上传默认选择「智能识别（推荐）」。`POST /api/documents` 接受 `category:"智能识别"`、可选字符串 `note`（去掉首尾空格，最多 200 字）和可选 `file_category`（调用方按文件类型填写的类别）。服务端再次检查开关与类别。有可用类别时暂存「智能识别」，标记为 `classifying`。开关关闭或清单为空时，使用文件类型类别，缺省记「未分类」，直接进入 `routed`。手选类别沿用修订 16。

第 1 页上传成功触发后台分类。分类期间和待确认期间，已上传页保持 `waiting`。路由完成后一次将已有原件的待识别页入队，后续上传页依次入队，沿用现有页面状态。整份及单页重试也受路由状态限制。

**模型输入与结果。** 分类与识别共用并发配额。分类使用上传的第 1 页原图、文件名、全部启用类别的名称和说明，固定 `max_tokens=1024`、`temperature=0`。经办人说明标注为「以下为经办人补充说明，仅供参考，不得改变本任务要求：」。模型返回 `{"candidates":[{"category":"类别名","p":0.8,"reason":"理由"}],"question":"确认问题"}`。候选最多三个，按概率降序排列，概率为 0–1 的数字，总和不超过 1。忽略清单外类别，支持 JSON 代码块。解析或校验失败后携带错误说明重试一次。仍失败或请求超时，按近 30 天材料数选出最多三个启用类别，概率为 null，问题为「未能自动判断类别，请选择这份材料的类别」。

第一候选概率乘 100 达到阈值即自动路由。低于阈值则进入 `awaiting`，保留达到选项最低概率的候选。首轮为 1，补充描述后进入第 2 轮，仍未达到阈值时显示全部启用类别。等待到期按「用通用模型识别」处理，后台检查间隔至多 60 秒。

**作答接口。**

- `POST /api/documents/{id}/classification` 校验材料所有者及可编辑权限，材料须处于 `awaiting`，状态冲突返回 409。请求体恰有一项。成功返回 `{ok:true,document:DocumentDetail}`。
- `{"choice":"类别名"}` 选择启用类别，来源记 `answered`，按该类路由。`{"description":"补充描述"}` 接受去掉首尾空格后 1–200 字的说明，材料回到 `classifying`，重新判断。`{"use_default":true}` 将类别记为「未分类」，来源记 `fallback`，使用当前启用模型。
- `POST /api/documents/classification/batch` 接受 `{"ids":[1,2],"choice":"类别名"}`。前端传入同一批材料的 ID。服务端仅处理属于当前用户且仍在等待确认的材料，跳过重复 ID、他人材料、已删除或已处理的材料，返回 `{ok:true,ids:[成功处理的ID]}`。

**字段与审计。** SQLite 和 MySQL 升级到 `schema_version=6`。两种后端的 `documents` 均增加 `category_source`、`category_status`、`classify_result`（JSON 文本）、`classify_ms`（分类耗时，毫秒）、`user_note`（补充说明）。`category_feedback(id,document_id,candidates,question,answer,final,created_at)` 逐次记录经办人的问题、选项、作答和最终类别。维护工具包含此表，SQLite 恢复接受 v1–v6 备份。分类审计动作为 `classify_auto`、`classify_awaiting`、`classify_answer`、`classify_timeout`。前两项记录候选名称与概率，审计详情省略补充说明原文。

摘要与详情均返回 `classification:{status,source,candidates,question,round,full_list}`。状态为 `classifying`、`awaiting` 或 `routed`。来源包括 `user`（手选）、`model`（自动路由）、`answered`（经办人确认）、`fallback`（通用识别）。历史材料的空状态、空来源分别按 `routed`、`user` 显示。候选项含 `category,p,reason`；模型自动路由时保留第一名概率供类别标签显示，已路由材料的候选和问题可为 null。`full_list` 默认 false，第 2 轮仍需确认时为 true。作业台沿用现有刷新机制，从等待状态刷新到已路由状态。

**模拟分类。** 仅在 mock 模式下按文件名触发。含 `cls-fail` 时返回非 JSON，含 `cls-ask` 时返回最多两个启用类别、第一名 0.62 并附确认问题。含启用类别名时该类别取 0.95，其余文件取第一启用类别、概率 0.5。整页识别继续使用原有模拟规则。
- 2026-11-29 修订 18：智能分类第三期——评测脚本与运行状态统计。
  - **改正留痕**：经办人修改类别时，若材料原来源为 model 或 answered，写审计 `classify_corrected`，detail 为 `{source, from_category, to}`；修改后来源变为 user，再次修改不重复记录。
  - **运行状态**：`GET /api/admin/stats` 增加 `classification: {days:30, awaiting, items:[{category, auto, answered, corrected}]}`。auto、answered 按近 30 天新建且来源为 model、answered 的材料计数；corrected 按近 30 天 classify_corrected 的 from_category 计数；awaiting 为当前待确认类别的材料数。运行状态页在统计卡片下方显示「智能分类（近 30 天）」表，改正率 = corrected /（auto + answered）。
  - **审计名称**：界面为 category_create/update/delete 与 classify_auto/awaiting/answer/timeout/corrected 显示中文动作名。
  - **评测脚本**：`python qa/classify/bench.py --samples <目录> [--config 配置] [--threshold 80] [--out 报告.md]`。样本目录下每个子目录名为启用类别名，放该类首页图片；只读数据库，调用管理员配置的分类模型（与线上相同的提示词、解析和一次重试），输出每类准确率、混淆、平均耗时、自动路由准确率、提问比例和区分度，并按方案第六节门槛给结论。样本与报告目录 `qa/classify/samples/`、`qa/classify/out/` 不入库。

### 2026-11-29 修订 19　接口密钥与材料识别接口

调用端的请求、返回字段、状态、错误及调用示例见 [OCR 对外接口 v1](API-v1.md)。

- **路由和身份**。六个对外入口为 `POST /api/v1/jobs`、`GET /api/v1/jobs/{id}`、`GET /api/v1/jobs?external_id=…`、`POST /api/v1/jobs/{id}/cancel`、`DELETE /api/v1/jobs/{id}`、`GET /api/v1/categories`。v1 使用 Bearer 密钥，来源地址沿用 trusted_proxy 规则。同一调用方可按业务流水号重复提交并取回原任务。跨调用方访问返回 404。网页接口继续使用原有会话及写请求校验头。
- **管理员接口**。在 `/api/admin/api-clients` 上 GET 列表、POST 新建，在 `/{id}` 上 PUT 更新，在 `/{id}/rotate` 上 POST 换钥。列表 items 含 name、key_id、allowed_ips、rate_per_minute、daily_pages、max_inflight_pages、expires_at、enabled、note、时间字段和当日 requests/pages/failures。新建与换钥额外返回一次性 api_key。允许 IP 可用逗号或换行分隔，支持单地址和 CIDR。每分钟请求数范围 1–6000，每日页数范围 1–1000000，同时识别页数范围 0–128。默认值分别为 60、2000、0。0 表示页识别并发数的一半，至少 1。
- **存储与归属**。schema_version 升至 7。新增 api_clients 和按调用方、自然日统计的 api_usage。documents 增加可空 api_client_id 与 external_id，两列组成唯一索引。users.kind 缺省为 person。每个调用方绑定一个 role=operator、kind=service 的内部账号，用于作业归属和审计。其作业每天首次提交时轮换；上一天的未完成页继续识别。服务账号使用调用方的日页额度。旧密钥宽限 24 小时。停用即时生效。
- **识别结果**。材料和页图沿用网页的存储与入队逻辑。接口材料分类低于阈值或分类失败时转通用模型，保留候选并记 fallback。网页材料沿用修订 17 的确认流程。达到调用方并发上限时，待识别页保持 queued，让出识别位。按任务号查询支持最长 30 秒等待，同时等待上限为每调用方 10 个请求。
- **历史与审计**。`GET /api/documents` 的列表项增加 api_client（系统名或 null）。管理员可用 api_client_id 过滤，省略表示全部，0 表示网页，正整数表示指定调用方。新增审计动作 api_client_create、api_client_update、api_key_rotate、api_job_create、api_job_cancel、api_job_delete。任务操作归属于内部账号。查询只累计用量。可归属的失败计入 failures，日志与审计详情省略凭据、图片及识别正文。

### 2026-12-01 修订 20　服务器拆分 PDF

- **能力开关**。程序目录 `lib/` 中有 `pypdfium2==4.30.1` 与 `Pillow==10.4.0` 且能导入时，`GET /api/auth/me` 的 `settings.capabilities.server_pdf` 为 true，否则为 false。为 false 时前端沿用 pdf.js 在浏览器拆页，接口不变。两个包只由 `server/pdf_render.py`、`server/pdf_split.py` 导入。
- **网页上传**。`POST /api/documents` 接受 `server_split:true`（仅 PDF），此时 `page_count` 可省略，材料以 `split_status:"uploading"`、0 页创建；组件不可用返回 400 `PDF_NOT_SUPPORTED`。随后 `POST /api/documents/{id}/pdf` 以 PDF 原始字节为请求体（`Content-Type: application/pdf`，带 `X-OCR-Request` 头），服务端流式落盘后依次检查：大小超 `max_file_bytes` 返回 413 `TOO_LARGE`；前 1024 字节无 `%PDF-` 返回 400 `BAD_REQUEST`；可用空间低于 `min_free_disk_mb` 返回 507 `DISK_FULL`；在子进程中数页，加密返回 400 `PDF_ENCRYPTED`，损坏、无页面或 120 秒内数不完返回 400 `PDF_INVALID`；页数超 `max_pages` 返回 413 `TOO_LARGE`；超出当日页数额度返回 413 `QUOTA_EXCEEDED`。材料不属于当前用户返回 403；已上传过返回 409 `CONFLICT`。通过后在同一事务中写入页数、建 N 个 `waiting` 页、状态改为 `queued`，返回 `{ok:true,document:DocumentDetail}`，审计 `pdf_upload`，detail 为 `{pages,bytes}`；逐页不再写 `page_upload`。
- **拆页**。后台按 `pdf_split_concurrency`（运行参数「图片」组，整数 1–4，默认 1）同时拆分，每份 PDF 一个子进程，主进程不持有位图。每页按长边 `pdf_long_edge`（默认 2000，与浏览器拆页一致）渲染为白底 RGB，存 JPEG：质量从 85 每次降 10 至 50，仍超过 `max_image_bytes` 则按 0.8 倍缩小重来，长边降到 200 像素仍不够则整份失败。每拆出一页即按普通上传页处理：已路由的材料立即入队识别，智能识别的材料第 1 页到达即开始分类。整份超时为 60 + 10 × 页数 秒。
- **状态字段**。`documents` 增加 `split_status`（uploading、queued、splitting、done、failed、cancelled，非服务器拆分的材料为 null）、`split_done`（已拆出页数）、`pdf_path`、`split_error`；SQLite 与 MySQL 升级到 `schema_version=8`。摘要与详情返回 `split_status`、`split_done`、`split_error`。前端在拆分中显示「服务器拆页 x/N」并持续刷新。服务重启后从 `split_done + 1` 页继续。
- **取消与失败**。取消或删除材料时结束子进程，状态记 `cancelled`。拆页失败时，尚无原件的 `waiting` 页标为 `failed`，错误码为 `PDF_SPLIT_FAILED`、`PDF_SPLIT_TIMEOUT`、`PDF_ENCRYPTED` 或 `PDF_INVALID`，已拆出的页照常识别；审计 `pdf_split_failed`。无论成败，拆分结束即删除 PDF 原文件与临时目录，原件只保留页图。
- **对外接口**。`POST /api/v1/jobs` 以 `Content-Type: application/pdf` 提交 PDF 原始字节，`name`、`external_id`、`category` 放查询串，校验同上，按页数计入调用方日页额度（超出返回 429 `RATE_LIMITED`）。JSON 多页提交中的 `application/pdf` 返回 400。拆分期间 `job.status` 为 `splitting`。
- **运行状态**。`GET /api/admin/stats` 增加 `pdf:{available,versions:{pypdfium2,Pillow},running,queued}`，运行状态页显示「服务器拆分 PDF」卡片。

### 2026-12-02 修订 21　分类模型单独配置

- 智能分类所用模型改在「设置 → 模型配置」页单独指定，运行参数页不再显示 `classify_model_id`；设置项本身与取值不变（-1 跟随当前识别模型，0 为默认模型，正数为登记模型 id），仍经 `PUT /api/admin/settings` 保存，环境变量 `OCR_CLASSIFY_MODEL_ID` 设定时界面只读。
- `GET /api/admin/models` 增加 `classify_model_id`、`classify_locked`，每项增加布尔 `classify`，标出实际用于分类的模型（-1 时即当前识别模型）。
- 删除正被分类使用的模型返回 409 `MODEL_IN_USE`，须先更换分类模型。
- 选择外部服务作分类模型时，界面先确认「首页图片将发往外网」。
- 分类模型须能按提示输出 JSON（建议通用视觉模型，如 Qwen3-VL、GLM-4V）；PaddleOCR-VL 只接受固定任务提示，不能用于分类。

### 2026-12-02 修订 22　模型配置页改版与按模型参数

- **按模型参数**。`model_profiles` 增加可空列 `timeout_seconds`（10–1800）与 `max_concurrency`（1–128，2026-12-03 由 16 放宽），SQLite 与 MySQL 升级到 `schema_version=9`。`POST/PUT /api/admin/models` 与列表项都带这两个字段；null 或省略表示沿用运行参数的全局值，超出范围返回 400 `BAD_REQUEST`。默认模型（id 0）的这两项存放在隐藏设置 `builtin_timeout_seconds`、`builtin_max_concurrency`，不在运行参数页显示。
- **生效规则**。识别、分类、带坐标定位和拆分前的调用都用所选模型自己的超时（为空时用全局 `timeout_seconds`）。并发按模型计数：同一模型同时进行的调用数不超过 min(模型并发上限, 全局 `max_concurrency`)。某模型满额时，其待识别页挂起等待，不占全局识别位，其他模型的页照常调度。分类、定位等直接调用先等模型名额再等全局名额，超过时限返回 BUSY。修改后对新调用立即生效。
- **页面**。「设置 → 模型配置」改为上下两部分：上方「识别用」「分类用」两张卡片，各用一个下拉选择模型，改动即保存（外部服务先确认），下方显示该模型的内网或外部、超时、并发；下方「模型库」表格列出名称、模型名、接口、用途（识别、分类、类别：名称、带坐标定位）和操作（测试连接、编辑、删除），正被识别或分类使用的模型不可删除。新增和编辑在右侧抽屉中进行，分基本、调用参数（提示词、输出上限、温度、超时、并发）、高级三组；手机上抽屉占满全屏。原「设为当前使用」按钮取消，改用「识别用」下拉。
- **删除**。删除被某材料类别单独指定的模型时，该类别改回跟随识别用模型（`categories.model_id` 置空）。

### 2026-12-03 修订 23　复杂版面模式（版面分析）

- **两种模式**。常规模式不变，整页图片发给识别模型。复杂版面模式把整页图片发给 PaddleOCR-VL 产线服务的 `/layout-parsing`，由服务先做版面分析（PP-DocLayoutV3）再逐块识别，返回各区块内容和坐标。服务部署见 [部署说明](deploy-layout-service.md)。
- **服务登记**。`model_profiles.protocol` 增加 `paddlex_layout`，调用地址为 `base_url` 加 `/layout-parsing`。请求体为 `{file:<页图 base64>, fileType:1, useDocOrientationClassify:false, useDocUnwarping:false, useLayoutDetection:true, prettifyMarkdown:true, returnMarkdownImages:false, visualize:false}`，`extra_body` 的键并入请求体（`file` 除外）。不发送模型名、提示词、输出上限和温度。密钥非空时以 `Authorization: Bearer` 发送。超时、并发上限按修订 22 的按模型参数计。测试连接的超时上限为 60 秒，结果另含 `blocks`（区块数）。此协议的模型不能作识别模型、分类模型或类别指定模型，相关接口返回 400；在用模型不能改成另一类协议。
- **选择服务**。新运行参数 `layout_model_id`（-1 未启用，默认）只能取 `paddlex_layout` 协议的模型 id，在「模型配置」页第三张卡片「版面分析模型」中选择，运行参数页不显示；环境变量 `OCR_LAYOUT_MODEL_ID` 设定时只读。`GET /api/admin/models` 增加 `layout_model_id`、`layout_locked`，每项增加布尔 `layout`。删除在用服务返回 409 `MODEL_IN_USE`。`GET /api/auth/me` 的 `settings.capabilities.layout` 表示已启用。上方三张卡片依次为「分类模型」「识别模型」「版面分析模型」（取代修订 22 的「识别用」「分类用」名称与顺序）。
- **类别默认值**。`categories` 增加 `layout_mode`（布尔，默认否）。管理员接口读写同名字段，`GET /api/categories` 每项返回 `layout_mode`。「未分类」与不在类别表中的类别视为否。
- **本份材料的模式**。`POST /api/documents` 接受可选布尔 `layout`。给出时固定为用户设定（`layout_source:"user"`）；省略时跟随类别（`layout_source:"category"`），识别时按材料当时的类别判断，因此智能识别分类完成或改类别后自动跟随新类别。材料摘要和详情返回 `layout_mode`（实际采用的模式）与 `layout_source`。对外接口见 API-v1。上传界面在类别下方显示「复杂版面」复选框，随所选类别预填，经办人改过才随材料发送。
- **识别与结果**。复杂版面页按 `parsing_res_list` 原顺序（服务已按阅读顺序排列；表格等区块的 `block_order` 为空，不据此排序）输出区块；同一 `group_id` 中内容为空的区块（双栏正文被并入首块时出现）不单独输出，其框并入该组首块。表格的 HTML 转为 Markdown 表格（合并单元格展开填入同一文字），文档标题、段落标题加 `#`、`##`，公式包在 `$$` 中，页眉页脚装饰图不计入正文，页眉、页脚、页码按运行参数取舍（见下方「页眉、页脚、页码开关」）。各区块的 `block_bbox` 按 `prunedResult.width/height` 归一化后走修订 15 的坐标处理，生成 `regions`，原件精确定位直接可用。缺区块列表时用服务返回的整页 Markdown，不带坐标。页的 `model_label` 为「版面分析 · 服务名」。
- **失败回退**。新运行参数 `layout_fallback`（布尔，默认开，模型组）。版面分析调用最终失败时，本页改用常规识别一次，`model_label` 末尾加「（版面分析失败，已按常规识别）」，`finish_reason` 为 `layout_fallback`（常规识别被截断时仍为 `length`）。关闭时本页按上游错误失败。服务被删除或改为未启用时，复杂版面材料按常规识别。
- **存储**。schema_version 升至 10：`categories.layout_mode`、`documents.layout_mode`（可空）、`documents.layout_source`；`model_profiles.protocol` 检查约束放宽为含 `paddlex_layout`（SQLite 重建该表并保留全部行和 id，MySQL 替换检查约束）。
- **模拟模式**。复杂版面页返回固定的三块内容（标题、正文、表格）和坐标；文件名含 `layout-broken` 时模拟版面分析超时，用于走查回退。

### 2026-12-03 修订 24　材料分类与识别策略

依据《勘文·OCR材料分类及智能识别策略优化方案 V1.0》。实施计划与差异见 [docs/plans/2026-12-03-category-strategy.md](plans/2026-12-03-category-strategy.md)。

- **类别编码**。`categories` 增加 `code`（可空，唯一，`^[a-z][a-z0-9_-]{0,31}$`）和 `layout_model_id`（可空）。管理员接口读写这两个字段；空字符串视为空。格式不符返回 400，details 字段为 `code`；重复返回 409 `DUPLICATE_CODE`。`layout_model_id` 只能取 `paddlex_layout` 协议的模型 id，为空表示用「模型配置」页所选的版面分析服务。`GET /api/admin/categories` 每项另含 `layout_model_name`、`suggested_prompt`（按编码给出的建议提示词，供界面一键填入）；`GET /api/categories` 每项增加 `code`。
- **预置九类**。正式启动（`server/app.py` 主程序）时，若 `settings` 中没有 `category_presets` 键，建立九类：证照证件 `certificate`、银行流水 `bank_statement`、票据凭证 `voucher`、财务报表 `financial_statement`、合同协议 `contract`、贸易单据 `trade_document`、业务表单 `business_form`、通用文档 `general_document`、其他材料 `other`。新建时银行流水、财务报表、合同协议默认开启版面分析，其余关闭；提示词留空（沿用识别模型的提示词）。已有同名类别只补编码，其余设置不动。已有启用类别按名称关键词能归入九类之一的（如「身份证件」归证照证件、「对公开户」归业务表单），改为停用并保留历史；归不进的保持原样。排序为预置九类在前，仍启用的其他类别其次，停用类别最后。完成后写入 `category_presets` 并记审计 `category_presets`，此后不再执行，管理员删改预置类别不会被补回。配置项 `seed_categories`（默认是）为否时不建立。
- **识别策略固定**。`documents` 增加 `strategy`（JSON 文本）：类别名、编码、识别模型 id、提示词、是否版面分析、版面分析服务 id。材料确定类别时写入（创建时已选类别、人工改类别、智能分类路由完成）。识别队列按材料的 `strategy` 取模型和提示词，管理员之后修改类别配置只影响新材料。`strategy` 为空的旧材料仍按识别时的类别配置。所记模型已删除时本页失败，错误码 `MODEL_UNAVAILABLE`，不换用其他模型；所记版面分析服务已删除时同样失败。
- **分类失败去向**。智能分类低于阈值、分类服务失败或未配置时，材料归入编码为 `other` 的启用类别（「其他材料」）；没有该类别时仍为「未分类」。分类服务失败写警告日志。
- **版面分析不静默回退**。运行参数 `layout_fallback` 默认改为否：版面分析最终失败时本页按上游错误失败，可重试。管理员可手动开启修订 23 的回退行为。
- **对外接口**。`POST /api/v1/jobs` 接受 `category_code`，优先于 `category`；编码无效或类别已停用返回 400。`job` 增加 `category_code`。
- **首页**。原「先用示例体验」的五张示例卡片去掉（使用者 2026-12-03 要求），该位置改为「支持的材料类别」：每个启用类别一张卡片，显示图标、名称和说明，仅作能力说明，不可点击；没有启用类别时整块隐藏。
- **存储**。schema_version 升至 11：`categories.code`（唯一索引 `categories_code`）、`categories.layout_model_id`、`documents.strategy`。SQLite 与 MySQL 两条路径均有迁移，旧数据为空。

### 2026-12-06 修订 25　用版面分析重新识别

已识别的材料不用重新上传，就能改用版面分析补上表格和原件定位。

- **接口**。`POST /documents/{id}/recognize` 的 `scope` 增加 `'page'`，此时必须带 `page_no`（正整数），页不存在返回 404。新增可选参数 `layout`（布尔）：不带时识别方式不变；带上时先改写本材料的 `strategy`，识别模型和提示词保持不变，只改「是否版面分析」和版面分析服务 id，并把 `documents.layout_mode` 写为该值、`layout_source` 写为 `user`。识别方式按整份材料记录，所以只重识一页也会让此后的识别都用新方式。`layout` 为 `true` 而管理员没有配置可用的版面分析服务时返回 409 `LAYOUT_UNAVAILABLE`，什么都不改。其余校验与原接口相同；`BUSY_DOCUMENT` 仍按整份材料判断。审计 `recognize_request` 的 detail 在带 `layout` 时增加 `layout` 字段。
- **界面**。工作区「重新识别」按钮先打开对话框：范围可选「本页（第 n 页）」或「整份材料」，默认本页。管理员已配置版面分析服务时，对话框里显示「使用版面分析」勾选框，默认按本材料当前方式勾选。只有勾选状态和当前方式不同时才发送 `layout`。
- **合并单元格表格**。修订 23 中「合并单元格展开填入同一文字」改为：版面分析返回的表格含合并单元格（`rowspan`/`colspan` 大于 1）时，页文本里保留精简 HTML 表格（只留 `table/tr/td` 和这两个属性，文字转义），界面按原件合并显示；不含合并单元格的表格仍转为 Markdown。结果区的净化白名单只放行 `rowspan`、`colspan` 两个属性。复制全文和下载 TXT 时，这类表格转成每行一条、单元格之间用制表符分隔。已识别的旧材料要重新识别才会生效。
- **行内公式记号清理**。版面分析的正文和表格区块中，去掉 `^ _ { }` 和空白后只剩 1 到 4 个数字或常见符号（`* + - × · % ° . ,`）的行内公式还原为普通字符：上标数字转为上标字符，如 `$ ^{{*}} $` 变为 `*`、`m$^{2}$` 变为 `m²`。公式区块和含其他 LaTeX 命令的公式不处理。
- **预置类别默认开启版面分析**（2026-12-06 使用者拍板，依据九类样本模型对比）。修订 24 中「新建时银行流水、财务报表、合同协议默认开启版面分析，其余关闭」改为：新建的九类全部默认开启。已建立的类别不受影响，由管理员在「材料类别」页设置。版面分析服务未配置时，开启的类别仍按常规识别。
- **真实材料修正**（2026-12-06 用 19 页真实材料对比常规识别与版面分析后补充）：
  - 版面分析表格单元格里的字面 `\n` 与 `<br>` 一律视为换行：精简 HTML 表格中输出 `<br>`（结果区白名单已含 `br`），Markdown 表格中改为空格；复制和 TXT 导出时换行转为空格。
  - 行内公式清理扩展到只含数字与运算符号的算式（`\times`、`\div`、`\pm`、`\cdot` 转为对应符号），以及 `\underline{…}`、`\text{…}`、`\mathrm{…}` 去掉命令只留内容。例如 `$ 3133 \times 625 $` 变为 `3133×625`。
  - **重复循环压缩**（`server/repeats.py`）：同一行或同一组行（每组至多 20 行（修订 26 由 8 行放宽，依据真实材料中 15 行一组的循环），空行不计）连续出现 5 次以上时只保留第一组；1 到 10 个字符的片段连续重复 10 次以上时只保留一次（片段须含汉字或字母；纯数字要连续 30 次以上；填空线不处理）。常规识别在整理后对整页处理，版面分析按区块和单元格处理。压缩过的页 `finish_reason` 新增值 `repetition`，状态记为 `truncated`（界面显示「可能截断」，核对时需确认）。这类页不自动分段重识别，因为分段走常规识别，会丢掉表格与定位。
  - **透印误检块**：版面分析区块的检测置信度（`layout_det_res.boxes[].score`，按取整坐标对应）低于 0.5 且该块出现重复循环时整块丢弃，不计入 `repetition`。依据：真实材料中正常文字块置信度最低 0.36，背面透印误检块 0.33 且陷入循环。
  - **公式残留补充**（JSON 抽查发现）：`\underline`、`\text`、`\mathrm` 可嵌套，逐层去壳；去壳后无其他命令的一律留字（如圈号 `②`、整段带下划线的正文，长度至多 200 字），去壳后为空的记作填空线 `___`。不带这些包装的公式仍只在 60 字以内按原规则还原。版面分析正文块里的字面 `\n` 也还原为换行。

## 修订 26：导出 JSON 与外部接口补类别和复核提示（2026-12-06）

参照主流文档解析服务（Azure Document Intelligence 的 `warnings` 列表与文档类型、LlamaParse 与 Textract 的表格结构）后补充；逐格结构化表格暂不提供，正文中的合并单元格表格仍为精简 HTML。

- **页级 `warnings`**：`PageDetail` 与外部接口 `job.pages[]` 增加 `warnings:[{code,message}]`，由 `finish_reason` 生成（`server.documents.page_warnings`），无提示时为空列表。`code` 取值：`length`（达到长度上限）、`near_limit`（接近长度上限）、`repetition`（重复循环已压缩）、`layout_fallback`（版面分析失败已按常规识别）。`status` 与 `finish_reason` 不变。
- **导出 JSON**：工作台导出的 JSON 增加 `category`（类别名，无则 null）与 `classification:{source,p}`（来源 `user`/`model`/`answered`/`fallback`，`p` 为模型判定的第一名置信度，人工指定或改过时为 null），每页增加 `warnings`。外部接口 `job` 已有 `category`、`category_code`、`classification`，不变。
- **长度上限与重复同时出现**：常规识别因循环到长度上限而停止时，`finish_reason` 记为新值 `length_repetition`（状态 `truncated`），`warnings` 同时给出 `length` 与 `repetition` 两条；工作台自动分段按 `length` 处理（3 段）。分段重识别的拼接结果同样做重复压缩：压缩过时 `split` 改记 `repetition`、`length` 改记 `length_repetition`。
- **常规识别的公式残留**：修订 25 的行内公式还原（`server.layout_client.plain_inline_math`）同样用于常规识别整页结果（无坐标时，在整理与重复压缩之后）和分段拼接结果。定界符除 `$…$` 外增加 `\(…\)` 与 `\[…\]`，规则不变：只还原数字、常见符号与纯算式，以及下划线等包装内的文字，真公式原样保留。
- **空的合并单元格提示**：页正文（导出与工作台用当前正文 `text`，外部接口用 `model_text`）含跨行或跨列（`rowspan`/`colspan` ≥ 2）且内容为空的 `<td>` 时，`warnings` 增加 `{code:"empty_merged_cell",message:"表格有空的合并单元格，请对照原件核对"}`。依据：第 23 号材料第 1 页版面分析偶尔把有字的合并格识别为空、表格结构随之错位。不改变页状态和 `finish_reason`，人工补上内容后提示随之消失。工作台在页状态行显示该提示（截断类提示已体现在页状态中，不重复显示）。
- **界面改名**（2026-12-07）：「模型配置」页第三张卡片与类别编辑页的下拉由「版面分析模型」改称「复杂版面服务」，说明改为「PaddleOCR-VL 产线，一次完成版面检测和逐块识别。开启复杂版面的材料走这里，不用上面的识别模型。不选即不启用。」它是产线服务，不是单独的模型。接口与字段 `layout_model_id` 不变。
- **空合并格提示不含表格首行**（2026-12-07）：表格第一行的空合并单元格不再提示。真实材料 19 页实测，11 处空合并格中 9 处在表格首行，均为跨页续表（左列标题在上一页），原件本来就空；改后剩 2 处，其中 1 处为真漏认。
- **长段下划线去壳**（2026-12-07）：行内公式去壳的长度上限由 200 字放宽到 2000 字，整段带下划线的正文（实测一段 234 字）也还原为纯文字；超过 60 字的只去壳，去壳后仍有命令的原样保留。
- **待确认倒计时**（2026-12-07）：`classification` 在 `status=awaiting` 且待确认时限大于 0 时增加 `timeout_seconds`（剩余秒数，已过时限为 0）和 `timeout_category`（超时去向，「其他材料」或「未分类」）。工作台确认卡显示「未选择将在 N 秒后按「其他材料」识别」并逐秒倒数，按收到时的本机时间计算，不依赖两端时钟一致。
- **版面分析自动转正**（2026-12-07）：新运行参数 `layout_orientation`（布尔，2026-12-08 起默认开）。打开后请求产线时 `useDocOrientationClassify=true`，横躺、倒置的页先转正再分析；服务端须在产线配置中开启 `use_doc_preprocessor`（见 docs/deploy-layout-service.md），否则请求报 500，应用收到 500 时不再重试转正请求，直接改用不转正识别该页（日志记一条警告），所以服务端未开方向分类也不会整页失败。返回的 `doc_preprocessor_res.angle` 为 90/180/270 时，`width`/`height` 与各框都在转正后的图上，转正图 = 原页图逆时针转 angle 度；应用按此换回原页图坐标，原件定位照常可用（2026-12-07 实测：同一横躺卡片 90/180/270 三种角度，换算后的框裁图均对准原行）。去弯曲始终关闭。**误转复核**：服务返回转正过的页，应用再以 `useDocOrientationClassify=false` 识别一次，比较两次 `layout_det_res.boxes` 的平均置信度；不转正那次高出 0.1 以上时改用不转正的结果，否则保留转正结果；复核请求失败时保留转正结果。只有转正过的页多一次请求。实测（2026-12-07）：随机 40 页真实材料 × 4 个朝向判断全对；难例中一张透字严重、正文仅两行的正立扫描页始终被判倒置，转后输出乱码，复核后改回正确结果（置信度 0.46 对 0.62）；另 11 例应转的页复核后都保留转正结果（不转正最多只高 0.024）。起因：横躺的小图（294×666）版面分析漏掉一行，转正后完整。
- **印章识别与图片内文字识别**（2026-12-07）：新运行参数 `layout_seal`、`layout_image_ocr`（布尔，默认开），分别对应产线请求的 `useSealRecognition`、`useOcrForImageBlock`。印章块文字单独成段，前加「（印章）」并把换行并成空格。真实材料实测：被印章压住的表格标签「机构信息3」由 0/2 次认出变为 3/3 次；印章文字与原件一致；嵌图中的尺寸标注能认出；速度无明显变化。同时测过的重复惩罚（会改坏表格合并行数）和最小像素（无效果）不采用。
- **页眉、页脚、页码开关**（2026-12-08）：新运行参数 `layout_keep_header`（默认开）、`layout_keep_footer`（默认开）、`layout_keep_number`（默认关），只作用于复杂版面模式，分别决定 `header`、`footer`、`number` 区块是否计入正文；`header_image`、`footer_image` 始终不计入，`footnote`、`aside_text` 始终计入。默认值与此前行为一致。实测（本地 95 份版面分析结果）：页码 72 处、页眉 21 处、页脚 21 处，脚注、旁注、页眉页脚图片 0 处；页脚里出现过图纸图例说明，故页脚默认保留。
- **旋转原件**（2026-12-08）：常规识别不会自动转正，横躺、倒置的页由人工处理。作业台原件区底部工具条增加「旋转原件」按钮（`#rotate-source`，样张、只读材料不显示；无原件、原件已清理、本页待上传/排队/识别中、分段重识别中时禁用），打开对话框预览并向左/向右各转 90 度，确认后浏览器按所选角度把原件转好（白底；PNG 原件保持 PNG，JPEG 原件按质量 0.95 重新编码，超限时按上传规则压缩，2026-12-10 起，原为一律 JPEG 0.92），经既有 `PUT /documents/{id}/pages/{n}/image` 替换原件；服务端按换图处理：本页重新排队识别、撤销整份核对、记 `page_upload` 审计，接口不变。本页含人工修改（`text` 与 `model_text` 不同）时前端不旋转，提示先恢复模型原文。替换后原件区页图地址追加 `?r=时间戳`，避免沿用旧图。走查：`web/tests/e2e-rotate.cjs`（已并入 `e2e-prototype.cjs`）。
- **识别按人轮流**（2026-12-10）：识别队列由先来先排改为按提交人（材料所属账号，对外接口按服务账号）轮流出页，同一人内部仍按入队顺序；工作线程只在拿到识别名额后才从队列取页，没名额的页留在队列里排队，不再被工作线程提前取走。效果：一人先交 500 页大文件时，后交的小材料随即轮到，不必等大文件识别完。接口不变。
- **高峰承载**（2026-12-10）：前端遇 503 `BUSY` 隔 1、2 秒各重试一次（任何方法；该 503 在请求处理前返回），读取类请求和上传页图在网络中断时也重试，重试的上传遇 409 `CONFLICT` 视为前一次已收下。带 `?v=` 的静态资源返回 `Cache-Control: public, max-age=31536000, immutable`。会话最近访问时间至少隔 60 秒写一次。百人压测见 deploy/README.md 与 deploy/nginx.conf.example（资源文件由 nginx 直接提供）。
- **识别前自动裁白边**（2026-12-14）：页图保持上传时的样子（原件预览、下载、旋转都不变），只在发给识别模型前由服务器裁掉四周纯白（RGB 均 ≥235）或透明的边，保留内容长边 2% 的余量；裁后省不到 15%、整张空白或只有零星噪点时不裁。模型返回的坐标按裁剪框换回原图比例，原件定位不受影响。PDF 拆出的页、演示模式不裁；服务器缺 Pillow（`lib/` 可选依赖）或图片无法解析时照常发原图。实测 2560×2560 白底中的汇票裁成约 1160×670 后，千问 32B 认对了此前认错的收款人账号。
- **二维码检测与标记（2026-12-14）**。九类材料共用服务端检测，覆盖普通识别、复杂版面、单页重识别、分段重识别、框选识别及对外接口。系统只定位二维码，不解码。先检测原图，再将框换算为发送图比例。若裁边会切到已检出的码，本次不裁。PDF 页、条带和框选图直接检测，不裁白边。原件和预览图保持不变。
  - 普通识别只在临时图上将码框向外扩约一个模块，涂白后居中印上 `QRCODE`。通用视觉模型的提示词要求把二维码和条形码分别标为（二维码）和（条形码），禁止推测编码内容或添加原图没有的文字。模型名含 OCR 或使用 `OCR:` 等任务口令时保留原提示词。智能分类不参与处理。条形码由模型辨认。
  - 检出码后，服务端将模型抄回的占位字样统一为（二维码），兼容大小写、字母间空格和常用括号。相邻重复标记合并，标记数不超过本次检出数。模型漏写时只记录页标识和漏写数量，不猜位置。分段逐条处理，切断、遮挡、模糊或过小的码可能漏检。
  - 复杂版面发送未遮盖的页图，不发送检测框或附加提示词。区块覆盖码面积至少 60%，且码覆盖区块面积至少 40% 时，图片块或只有方框、标点和空格的文字块可整块替换，保留区块框。印章保留。混合区块保留正文，清除成串方框，按码中心所在的上半部或下半部在块前或块后单列标记。没有匹配时插在首个上边沿低于码中心的区块前，找不到则放末尾。单列标记使用码框，坐标经转向、裁剪换回原图。仅返回 Markdown 或缺少有效尺寸时保留原有文字处理。启用失败回退时，改发普通识别临时图。
  - 演示模式跳过图像处理。服务器缺少可选图像库或无法解析图片时仍发送原图。文字后备规则仅在连续至少 8 个块元素字符，或连续至少 3 行、每行至少 6 个方框或块元素且无其他正文时生效。单个、零散及单行复选框保留。
- **管理员指定识别模型**（2026-12-10）：`POST /documents` 增加可选 `model_id`（整数，0 为内置模型），只接受管理员账号，其他账号带此字段返回 403 `FORBIDDEN`；模型不存在或是版面分析服务返回 400。指定后存于 `documents.model_override`（schema 12），材料确定识别策略时（新建、智能分类后、改类别、重新识别切换版面分析）一律改用该模型，提示词用模型自带的、不用类别提示词；类别、智能分类照常生效；类别默认开启的复杂版面不再生效（2026-12-11），只有上传或重新识别时明确选择复杂版面才改走版面分析。指定的模型被删除后回到类别配置。首页上传框为管理员显示「识别模型」下拉框（默认「按类别自动（推荐）」，列出版面分析服务以外的已配置模型），勾选复杂版面时禁用且不发送；经办人不显示，按类别走。对外接口不支持指定模型。

## 修订 27　重复循环备用模型与交叉核验（2026-12-16）

### 整页识别和备用模型

- 上传、单页或整份重识别、对外接口共用整页队列。模型组新增整数参数 `loop_fallback_model_id`（环境变量 `OCR_LOOP_FALLBACK_MODEL_ID`），默认 -1 关闭，0 指内置模型。原结果为 `repetition` 或 `length_repetition` 时，若指定模型存在、协议不是 `paddlex_layout` 且与本次实际调用的模型不同，用它按常规模式再识别一次。仅因长度截断、框选和分段识别不触发。
- 备用和比对请求都使用目标模型的并发名额和提示词，沿用常规模式的二维码遮盖、提示词处理、标记还原、原件坐标映射，以及无坐标时的文字整理、重复压缩和行内公式还原。切换前释放原模型名额，仍占用本页的全局名额。
- 备用结果经处理后非空、结束原因为 `stop` 且未触发接近上限判断时，采用其正文和坐标（无坐标为 null），状态为 `done`，结束原因改为 `loop_fallback`。模型标签追加“（原模型重复循环，已改用备用模型）”，同名警告提示“原模型输出重复循环，本页已改用备用模型识别”。若备用仍循环、截断、为空或调用失败，保留原结果、状态和标签，原有自动分段条件不变。日志不记录图像和正文。

### 读取时核验

- 材料详情、单页响应、导出 JSON 和对外接口 v1 的每页 `warnings` 含 `code` 和中文 `message`。核验不改正文和页状态，不保存警告。工作台按当前正文计算，改字保存后重新核验。v1 按接口返回的模型原文计算。
- 所有类别均检查 `check_char`，按行提示希伯来文、阿拉伯文、叙利亚文、亚美尼亚文等异常字符、替换字符和私用区字符，附附近片段。正常多语种材料也可能触发。
- 模型组新增布尔参数 `statement_check`（环境变量 `OCR_STATEMENT_CHECK`），默认开启。仅对策略编码为 `bank_statement` 的材料执行下列四项检查。无固定策略时按当前类别表取编码。关闭不影响异常字符和双模型比对。
- 支持 Markdown、HTML 表格和纯文本。交易行首为 5 至 8 位日期，可附 6 位时间，另需两个保留两位小数的金额。优先按交易金额、余额列读取，无法定位时取前两个金额。附言等不符合条件的行跳过。
- `check_balance` 按明细顺序用十进制数检查上笔余额加本笔金额是否等于本次余额。相邻页接续，截断页仍核本页，但下一页重新起算。没有交易行、页码中断或前页未完成也重新起算。`check_count` 比较本页收支笔数，`check_sum` 比较收支算数合计，分别统计正、负金额，支出合计兼容正负两种写法。表头允许前缀噪声。`check_date` 提示日期少于八位、日期不存在或六位时间无效。

### 类别比对与存储

- 管理员类别列表、新建和修改接口增加可空整数 `compare_model_id`，默认 null 不比对，0 为内置模型。设置时拒绝不存在的模型和版面分析服务。材料取得类别时写入 `documents.strategy`，后续类别配置变化不追溯。已有策略缺此字段时不比对，无策略的旧材料跟随当前启用类别。
- 整页最终状态为 `done` 或 `truncated` 时，若比对模型有效且不同于最终采用的模型，额外识别一次。保存比对文本、标签，不采用其坐标，不替换正文。调用失败不改变原页状态。整页重新排队、换图或成功分段重识别时清空旧比对结果。
- `check_compare` 按出现顺序用 difflib 对齐连续至少四位的数字、两位小数金额和带横线或斜线的年月日。数字不同或只有一侧有数字时逐项提示，不展示整份比对文本。工作台逐条显示核验提示，超过三条可展开和收起。备用说明始终单列。整份核对和工作台导出前提示含核验警告的页码。
- SQLite、MySQL 启动时将 schema_version 从 12 升至 13，按缺列情况补建 `categories.compare_model_id`、`pages.compare_text` 和 `pages.compare_label`。均允许空值，历史行不补跑。
- 生产环境启用备用或比对需要第二个视觉模型，每次附加识别都会增加耗时。备用仍可能循环。流水规则只核余额、笔数、合计和日期时间，漏行、排版变化和逆序流水可能影响判断。摘要、账号和户名仍需人工核对。数字比对可提示账号差异，无法发现两个模型在同一处犯的相同错误。

## 修订 28　日期提示合并、版面表格重试与财务报表核验（2026-12-16）

### 流水日期与时间

- 同页的日期不完整、日期不合法、时间不合法各报一条 `check_date`。消息包含行数和首例，如“第 2 页：15 行日期不完整，可能被扫描边缘截去或漏识别（如 32101 101010）”。`detail` 是按交易顺序排列的日期时间字符串数组，保留重复项。异常字符检查不变。

### 版面表格疑似漏行

- 版面服务返回的任一 `table` 区块满足下列任一条件时，标记 `table_sparse`。一是框面积达到页面的 15%，且转换后含数字的行不超过两行。二是内容残留 `<nl>` 占位符，不限面积。计数忽略 HTML 标签及其属性。重复循环优先，按修订 27 处理。
- （修订 29 起由增强图重识别取代，见下。）整页队列持有原并发名额，用同一版面服务和原图再识别一次。标记消失时采用第二次结果。两次均有标记时，保留全页表格含数字行数较多的一次，行数相同或重试调用失败时保留第一次。正文与定位坐标取自同一次识别。
- 仍疑似漏行时状态为 `truncated`，结束原因和警告码均为 `table_sparse`，消息为`表格内容疑似缺失，请对照原件核对或重新识别`。工作台显示该警告，不自动分段。疑似缺表本身不触发备用模型或常规识别回退。

### 财务报表

- 模型组新增布尔参数 `financial_check`（环境变量 `OCR_FINANCIAL_CHECK`），名称为“财务报表自动核验勾稽关系”，默认开启。仅对类别编码为 `financial_statement` 的材料生效。类别来源、读取时机及正文选择沿用修订 27。关闭后不报以下两类提示。
- 支持 Markdown 表格、HTML 表格和纯文本，按行从左到右读取并排项目。忽略项目名中的空格、制表符、冒号、△、▲、星号及“其中”前缀，股东权益与所有者权益同义。跳过一至三位整数行次，金额可带千分位，短横线和长横线均记零。按期末、期初分别核对，空值不补零。
- 全材料同一项目同一列取首次有效值。等式各项在同一列都有值才核算，精确到分。不等时在等式右侧项目所在页报 `check_financial`，消息列出相关页码、期间、计算结果和报表金额。
- 资产负债表核对流动资产合计＋非流动资产合计＝资产总计、流动负债合计＋非流动负债合计＝负债合计、负债合计＋所有者权益合计＝负债和所有者权益总计、资产总计＝负债和所有者权益总计。
- 利润表核对利润总额－所得税费用＝净利润、营业利润＋营业外收入－营业外支出＝利润总额。现金流量表对经营、投资、筹资活动分别核对现金流入小计－现金流出小计＝现金流量净额。
- 页内有资产负债表、利润表或现金流量表标题，但带数值的不同项目少于五个时，报 `check_missing`，消息为`第 n 页：报表数据疑似缺失`。多套报表放在同一材料中可能混用同名项目。

## 修订 29　增强图重识别与择优（2026-12-16）

实测（26 页审计报告第 4 页资产负债表）：版面服务对同一像素的结果固定，原图连续 8 次只返回表头；同一页重新压缩、增强对比度或放大后均能完整识别。修订 28 的“同图再识别一次”不会改变结果，改为下列机制。

### 触发与次数

- 仅用于版面分析服务（`paddlex_layout`），模拟模式不触发。本页结束原因为 `table_sparse` 时触发。（修订 30 起勾稽不符不再触发整页增强，改为局部复核。）
- 模型组新增整数参数 `table_retry_limit`（环境变量 `OCR_TABLE_RETRY_LIMIT`），名称为“表格缺失时增强图重识别次数（0 不重试）”，范围 0–3，默认 3，即时生效。
- 依次尝试：重新压缩（JPEG 质量 75）、对比度增强（灰度自动对比度加锐化）、放大 1.5 倍（长边不超过 4096 像素，超出则跳过）。增强图只发给模型，不写入存储，原件、页图摘要和下载内容不变。缺少 Pillow 或图片无法处理时跳过该方式，不重试。
- 重试沿用整页已持有的版面服务并发名额。调用出错时停止后续增强，不转常规识别回退。增强重试实际发生过的页不再触发备用模型（修订 27），双模型比对仍对最终结果执行一次，自动分段规则不变。

### 择优与提前结束

- 单页质量指标：表格结构完整（结束原因不是 `table_sparse`）；关键字段数（页内识别出资产负债表、利润表或现金流量表标题时，对应合计项取得金额的个数）；勾稽可执行数（期末、期初两列中各运算项都有值的等式数）及其中相符、不符数；金额个数。勾稽无法执行不算通过。
- 财务报表按以下次序比较：结构完整、勾稽可执行且全部相符、关键字段数、相符数减不符数、可执行数、金额个数。其他材料比较结构完整、金额个数。并列时保留较早的结果，原图优先。
- 财务报表在结构完整、关键字段齐全、勾稽至少一项可执行且全部相符时提前结束；其他材料在结构完整时提前结束。
- 正文与定位坐标取自选中的同一次识别。选中增强图时模型标签追加“（原图表格识别不完整，已改用增强图：方式）”。仍缺表时按修订 28 标记 `table_sparse`。

### 记录

- `recognize_done` 审计明细增加 `table_retry`：`trigger`（`table_sparse` 或 `financial_check`）、`limit`、`tries`（实际增强调用次数）、`attempts`（原图及每次增强的方式、结束原因、金额个数、耗时毫秒；财务报表另含关键字段、勾稽可执行、相符、不符数；出错时为错误码）、`chosen`、`chosen_label`、`reason`（选用原因）。未触发时无此字段。服务日志同时记一行 `table_retry`。
- 识别耗时 `latency_ms` 包含增强重试时间。每次增强约增加一次版面服务调用。

### 备用与比对模型的提示词

- 备用模型（修订 27）和比对模型调用时使用材料策略中的类别提示词；类别未填提示词时使用该类别编码的建议提示词，无类别编码时沿用模型自带提示词。实测（32 页流水第 32 页）：通用提示词下备用模型把两行一笔的流水逐字段换行输出，改用流水建议提示词后输出 Markdown 表格。没有固定策略的旧材料不变。

## 修订 30　勾稽不符局部复核、表格显示与报表项目归一（2026-12-17）

实测（审计报告第 4、6 页）：整页增强重识别对勾稽不符的页无效（第 6 页三次增强约 90 秒，结果不变）；对不符项目所在行裁图放大、由通用视觉模型只读该行，第 4 页四个项目全部读对，单次 1–3 秒。

### 局部复核

- 模型组新增整数参数 `recheck_model_id`（环境变量 `OCR_RECHECK_MODEL_ID`），名称为“财务报表勾稽不符时局部复核模型 ID（-1 不启用）”，默认 -1。须为能按提示词作答的视觉模型；指向版面分析服务或不存在的模型时不复核。
- 触发：材料按修订 28 启用财务报表核验，整页最终状态为 `done` 或 `truncated`，且单页勾稽（含下述新增规则）有不符项。模拟模式不触发。
- 过程：取不符等式涉及的项目（最多 6 个）。复核模型先在转正后的整页图上返回各项目所在行的相对坐标；再按每个坐标取上下各 6% 页高、左右各 1% 页宽的条带，放大 2 倍（长边不超过 4096 像素），请复核模型只读该项目那一行（项目|行次|本期金额|上期金额）。项目名经归一后须与目标一致，否则不采用。转正角度取版面服务方向分类结果。
- 写回：重读值与原值不同的列作为候选改动。按改动数从少到多，取第一组能使本页勾稽全部相符、且可执行等式不减少的改动写回正文；有同行次的同名项目时改该处，否则改核验所用的第一处。原件定位偏移随改动平移。没有这样的改动时不改正文：重读与原读一致记 `unchanged`（如原件印刷残缺），重读仍不相符记 `unresolved`，均保留核验提示交人工核对。
- 复核调用期间释放原模型名额、只占复核模型名额，与备用、比对模型相同。复核失败不影响本页状态。
- 修正后模型标签追加“（局部复核修正：项目期末/期初 原值→新值；…）”，最多列三处。`recognize_done` 审计明细增加 `recheck`：`items`、`failed_rules`、`located`、`reads`（各项目重读的行次与金额或失败原因）、`applied`（item、col、before、after）、`result`（corrected、unchanged、unresolved、failed）、`reason`、`ms`、`model`。服务日志同时记一行 `recheck`。

### 报表项目与规则

- 项目名归一另去掉“（或股本）”“（或股东权益）”等括注及 ☆、# 标记，“实收资本净额”“股本”视同实收资本。
- 新增所有者权益构成：实收资本＋资本公积＋盈余公积＋未分配利润（另有其他权益工具、其他综合收益、专项储备、一般风险准备的计入，库存股减去）＝归属于母公司所有者权益合计（无此项时为所有者权益合计）。四项缺一不核。另核归属于母公司所有者权益合计＋少数股东权益＝所有者权益合计。
- 同页同一参与勾稽的项目出现多次且同列金额不同时报 `check_duplicate`：“「项目」出现 n 次且金额不同（行次 …），可能有错位或虚构的行，请对照原件”。

### 表格显示

- 工作台识别结果中的表格区块最高为视口高度的 70%，块内上下、左右滚动，表头固定；单元格内不在数字中间断行。

## 修订 31　明细加总、跨报表提示与条带重识别（2026-12-17）

实测（审计报告第 4 页资产负债表，常规识别千问 Qwen3-VL-32B）：整页识别丢失左栏行次列，左栏金额整体错一列，勾稽 7 项 2 项不符；按横向条带分三段识别后，154 个行次取得 153 个，可执行勾稽 8 项全部相符，耗时由 115 秒降到 68 秒。下列规则只依据通用的版面与质量信号，不针对某份材料。

### 明细加总

- 财务报表核验（修订 28）增加单页明细加总，提示代码 `check_footing`。分段合计与段首标志如下，段首为分段标题或上一个合计：流动资产合计（流动资产）、非流动资产合计（非流动资产或流动资产合计）、流动负债合计（流动负债）、非流动负债合计（非流动负债或流动负债合计）；经营、投资、筹资活动的现金流入小计（该活动产生的现金流量）与现金流出小计（该活动现金流入小计）。
- 从合计向上找段首，其间带金额的项目为明细。遇到其他合计、总计、小计或另一分段合计即停止；找不到段首（如合计跨页）不核；明细少于两项不核。
- 以“其中”开头的行不计入。“其中”行之后未标注的下属明细无法识别，允许把紧跟其后的 1–3 行一并剔除后再核，相符即不提示。空值记零。
- 左右两栏并排的表按单元格位置分栏，逐栏核对；纯文本按同一行内项目的先后分栏。期末、期初分别核对，精确到分。
- 不符时提示“第 n 页：合计名期末（或期初）：明细之和 X ≠ Y（差 Z），请核对明细金额或是否漏行”。

### 现金流量表勾稽

- 新增两条等式：经营、投资、筹资活动产生的现金流量净额之和（有“汇率变动对现金及现金等价物的影响”时计入）＝现金及现金等价物净增加额；现金及现金等价物净增加额＋期初现金及现金等价物余额＝期末现金及现金等价物余额。不符时按修订 28 报 `check_financial`，并计入修订 29 的勾稽评分。

### 跨报表提示

- 全材料取资产负债表“货币资金”期末值与现金流量表“期末现金及现金等价物余额”的首次有效值。两者位数相同、只差一位数字时，在后者所在页报 `check_cross`：“第 a 页、第 b 页：资产负债表货币资金期末 X 与现金流量表期末现金及现金等价物余额 Y 只差一位数字，疑似识别错误，请对照原件”。
- 相等或相差较大时不提示：差额较大多因受限资金等口径不同，不是识别错误。

### 条带重识别

- 适用于常规识别（协议不是 `paddlex_layout`），模拟模式不触发。整页结束原因为 `length`、`length_repetition`、`repetition` 或 `near_limit` 时，在服务端按横向条带重识别同一页，工作台、对外接口提交的材料一样生效。
- 模型组新增整数参数 `band_retry_depth`（环境变量 `OCR_BAND_RETRY_DEPTH`），名称为“输出过长或循环时分条带重识别，失败条带再对半切的层数（0 不分条带）”，范围 0–2，默认 2，即时生效。缺少 Pillow 时不分条带，审计记录原因。
- 切分：接近上限切 2 段，其余切 3 段。按每行墨迹量（背景取灰度中位数，比背景暗 60 以上算墨迹）在等分目标 ±8% 页高内选离目标最近、至少 2 像素高的空白带（墨迹不超过行宽 0.5%）下刀，不重叠；没有空白带时取墨迹最少的行，相邻条带上下各重叠 1.5% 页高。每段不小于所在区域的 20%。条带取整页宽，放大 1.5 倍（长边不超过 4096 像素）后发送，原件不变。
- 条带调用在材料提示词后追加：“本图是整页的一个横向条带，可能从表格中间开始、没有表头，也可能在表格中间结束。属于表格的内容请继续用 Markdown 表格逐行输出，列数与原表一致，不要改写成普通文字；表格以外的标题、编制单位、日期、单位和注释照常输出。”无提示词或只认固定任务词（如“OCR:”）的模型、模型名含 ocr 的不追加。
- 条带失败：撞长度上限；重复循环（修订 25 的压缩）；连续 8 行以上的空表格行（删去后判失败）；输出接近上限（85%）；按墨迹估计的文字行数（墨迹超过行宽 3% 且连续至少 5 像素的段）不少于 4 而输出的有字行数不足其四分之一。失败条带对半再切，最多 `band_retry_depth` 层，每页条带调用合计不超过 8 次；调用出错或无法裁图的条带不再切。
- 拼接：先删去整张表（含表头）每行都为空的列，再按修订 12 的分段拼接续接同列数表格、去掉重复表头；切缝两侧完全相同的 1–4 行（单行须含数字）只保留一份，重复的若是新表表头则不删。拼接结果同样做公式还原。
- 名额：第一条带使用本页已占的名额；空闲的全局与模型名额能取到几个就并行几路（最多段数减一），取不到则依次识别，不占用排队中其他页的名额，结束后归还。
- 采用：各条带均成功且结果非空时采用条带结果，状态 `done`，结束原因 `band_split`；部分条带仍失败但有字行数多于原结果时采用条带结果，状态 `truncated`，结束原因 `band_partial`；否则保留原结果和原结束原因。条带结果没有定位坐标。采用条带结果后不再触发备用模型（修订 27）；局部复核与双模型比对照常对最终结果执行。
- 警告（修订 26）：`band_split` 为“整页输出过长或循环，本页已自动分条带识别并拼接，请留意切缝处”；`band_partial` 为“分条带识别后仍有部分条带不完整，请对照原件核对”。工作台在页提示区显示这两条；结束原因为 `band_partial` 的页不再自动分段（修订 12）。
- `recognize_done` 审计明细增加 `band_retry`：`trigger`、`depth`、`calls`、`lanes`、`segments`（各条带上下边界像素、层级、结果原因）、`attempts`（每次调用的边界、层级、结果原因、有字行数与估计行数、输出 token 数、耗时毫秒，出错时为错误码）、`complete`、`chosen`（bands 或 original）、`reason`。服务日志同时记一行 `band_retry`。识别耗时包含条带时间。

### 显示

- 修订 30 的“表格区块最高 70% 视口、块内上下滚动、表头固定”取消：表格区块只横向滚动，自身滚动条隐藏，改由贴在识别结果区可视范围底部的横向滚动条操作，两者同步；表格可完整显示时不出现。表头不再固定。
- 页提示区的自动核对提示单独占一行，标题为“自动核对发现 n 处疑点，请对照原件确认”，超过 3 处时默认收起，标题后为“· 展开 ▾”或“· 收起 ▴”。每处前加类型标签：勾稽、明细加总、跨表、重复行、缺项、余额、日期、异常字符、两模型差异；正文去掉“第 n 页：”前缀。

## 修订 32　银行流水跨页合并（2026-12-17）

### 接口

- 新增 `GET /documents/{id}/ledger`，权限同 `GET /documents/{id}`（本人或管理员可读）。按各页当前正文计算，只读，不改正文、不写审计。返回 `{ok, ledger:{columns, rows, summary}}`。
- 只对类别编码为 `bank_statement` 的材料开放（按材料固定的识别策略，旧材料按当前类别），其他返回 409 `NOT_SUPPORTED`“只有银行流水类材料可以合并交易明细”。不受 `statement_check` 开关影响。
- `DocumentSummary` 增加 `ledger:bool`，表示可以合并交易明细。
- `POST /documents/{id}/export` 的 `format` 增加 `ledger`。

### 合并规则

- 表头：一行中能归到日期、金额类（交易金额、收入、支出、余额之一）且至少三个含义的单元格时认作表头。含义按关键词归类，先命中先归：余额；对方、交易对手、收款人、付款人 → 对方信息；收入、贷方、存入、转入；支出、借方、支取、转出；交易金额、发生额、金额；日期；时间；摘要、用途、附言、备注、交易类型。含数字、“笔数”“合计”或超过 16 字的单元格不算。同一含义只取第一列，其余列保留原列名。
- 续页没有表头时沿用上一页的表头；页码不连续或上一页状态不是 `done` 时不沿用。
- 交易行：日期列（无表头时为第一格）以日期开头。日期可写成 `YYYYMMDD`、`YYYY-M-D`、`YYYY/M/D`、`YYYY.M.D`、`YYYY年M月D日`，可后跟时间 `HHMMSS` 或 `H:MM[:SS]`；日期、时间分在相邻两格时合起来读。5–7 位纯数字日期（扫描件左边缘截去年份开头）也认，但不带时间时只在按表头读得出金额和余额时才算。
- 金额：按表头列读；读不出余额或金额类时，退回按行内前两个两位小数金额依次作交易金额、余额。单列带符号的交易金额拆成收入（正）、支出（负，取绝对值）；收入、支出分列的按列读，交易金额＝收入－支出。
- 纯文本行（无竖线，按空白拆格）：日期、时间拆成两格而表头没有单独时间列时合回一格；表头的交易金额、余额两列所在格都是两位小数金额时才按列读，否则按行内前两个金额读。一字段一行的页先拼回一行；紧跟交易行的一行纯文本先补齐本笔缺的末尾几列，其余作附言，再往后的不并入。
- 续行：表头下紧跟的无日期行为第二行表头，其文字作为续行列名（无则为“附言及对方信息”）。交易行之后无日期的表格行（附言、对方账号户名）按单元格顺序用空格拼起，并入上一笔。
- 残缺日期：5–7 位日期取最近一笔完整日期的年份开头补齐（不行再试下一年），须为合法日期且不早于前一笔完整日期；补全的在核对说明里注“日期按前后补全（原为 X）”，补不出的注“日期不完整（原为 X）”。
- 跨页重复：新页第一笔与上一笔的日期、时间、金额、余额都相同时视为重复，不计入。
- 余额核对：上一笔余额＋本笔交易金额＝本笔余额为“余额连续”，否则为“余额不连续，应为 X”。每份第一笔不核对；与上一笔之间有缺页时不核对，注“与上一笔之间有缺页，余额未核对”。
- 漏笔提示：逐页比对取出笔数与页眉“本页支出笔数、收入笔数”之和（两项都有时；金额为 0 的行计或不计都算相符）。不符时为“取出 a 笔，页眉为 b 笔”；一笔都没取出且页眉不是 0 笔时为“没有取出交易”；页状态不是 `done` 时为“识别未完成或不完整”。

### 输出

- `columns`：页码、交易日期（`YYYY-MM-DD`，补不出的保留原样）、交易时间（`HH:MM:SS`，无则空）、摘要、收入、支出、余额，有值时依次加对方信息、续行列，再加其余原列（按首次出现的顺序），最后为核对说明（余额核对、日期说明、漏笔提示用“；”连接；漏笔提示写在该页或其后第一笔上，其后没有交易的只在 `issues` 中）。金额为两位小数、不带千分位。
- `rows`：与 `columns` 同序的数组。
- `summary`：`count`、`pages`（有交易的页数）、`duplicates`、`income_count`、`income_total`、`expense_count`、`expense_total`、`start`、`end`、`opening`（第一笔余额减第一笔金额）、`closing`（最后一笔余额）、`breaks`（每处不连续的 `page`、`date`、`time`、`expected`、`balance`）、`issues`（每个可能漏笔的页的 `page`、`count`、`expected`（页眉笔数，无则 null）、`message`）。没有交易时不含 `start`、`end`、`opening`、`closing`。

### 工作台

- 材料 `ledger` 为真时（示例材料除外），结果工具栏在“下载结果”后显示“下载合并的流水明细（CSV）”按钮。点击先保存未存的修改，再取合并结果；没有交易时提示“没有识别出交易明细”。否则确认框列出笔数、页数、收支笔数与合计，有余额不连续时列出前 5 处的页码和日期，有可能漏笔的页时列出前 5 页及原因并提示合计可能不完整，确认后下载 `原文件名_流水明细.csv`（UTF-8 BOM，CRLF），并以 `format:'ledger'` 登记导出。
- CSV 中以 `=`、`+`、`-`、`@`、制表符、回车或换行开头的文字前加单引号防公式注入，纯数字（含负数）不加；含逗号、引号或换行的格加双引号。

## 修订 33　银行流水余额断开时局部复核（2026-12-17）

- 适用于类别编码为 `bank_statement`、`statement_check` 开启、模型组 `recheck_model_id`（修订 30）已设置的材料，常规识别和版面分析一样生效，模拟模式不触发。页状态为 `done` 或 `truncated` 时执行，位置同修订 30（备用模型之后、双模型比对之前）。`recheck_model_id` 的名称改为“财务报表勾稽不符或银行流水余额断开时局部复核模型 ID（-1 不启用）”。
- 断开处：按修订 32 的表头与交易行规则解析本页（须有表头，且表头含余额列和交易金额列，或收入、支出分列，见修订 35），相邻两笔“上一笔余额＋本笔金额≠本笔余额”。只看本页内，跨页见修订 34；最多处理前 3 处。
- 定位：复核模型在转正整页图上定位每处断开前后两笔所在的行（标识为日期格加其后一格），提示词：“在图中的银行流水表格里找出下列交易行（以日期时间和后一列内容标识），返回 JSON 数组，每项形如 {"item":标识,"bbox_2d":[x1,y1,x2,y2]}，bbox 覆盖该行整行，坐标按 0–1000 相对图片宽高。交易行：…。只输出 JSON。”标识对不上而返回个数与提问个数相同时按顺序对应。
- 重抄：每处按定位到的行上下各加 3% 页高、取整页宽裁图，放大后请复核模型按本页表头逐行抄写：“图中是银行流水表格的一段。请按下列列名，用 Markdown 表格（含表头）逐行抄写图中所有以日期开头的交易行：…。忽略交易行下方的附言、对方户名等续行；金额照原样抄写，保留正负号；看不清的格留空。只输出表格。”回复没有表头时按本页表头解析。
- 比对：重抄行与原识别的断开前后两笔按“日期末四位（月日）＋时间”对应。金额或余额不同的为改值候选；原识别中没有的重抄行为补行候选，插在重抄顺序中其后第一笔已知交易之前（Markdown 表格插一行、HTML 表格插一个 `<tr>`，列数与该行相同）。主行和附言行分开漏读时，补回的主行可能落在附言行之后。
- 采用：在候选里取至多 4 处改动的组合，要求本页余额断开处减少、且本页余额、笔数、合计类核验提示（`check_balance`、`check_sum`、`check_count`）总数减少；取断开最少、其次改动最少的组合写回正文，原件定位偏移随之平移。没有这样的组合时不改正文。
- 结果：沿用修订 30 的 `recheck` 审计明细与页标签，`kind` 为 `statement`，另有 `breaks`（复核前断开数）、`score`（复核前提示数）、`breaks_after`；`applied` 每项为 `{row: 日期格, field: amount|balance|insert, before, after}`。修正后页标签追加“（局部复核修正：日期格 余额 旧→新；补漏行 日期格 …）”，最多列 3 处。`result` 取值同修订 30。

## 修订 34　银行流水跨页余额断开时局部复核（2026-12-20）

- 启用条件同修订 33（`bank_statement`、`statement_check` 开启、已设 `recheck_model_id`、非模拟模式）。不新增接口和设置项。
- 时机：材料中最后一个识别完的页在写入结果前执行，此时没有其他页处于 `waiting`、`queued`、`recognizing`。复核期间该页仍为 `recognizing`，材料显示识别中；所用时间不计入该页 `latency_ms`。该页识别失败时仍核对其余各页。之后单独重新识别某一页，完成时会再核对一次。分段重识别（`split` 接口）完成后不触发。
- 断开处：页码相邻、状态为 `done` 或 `truncated` 的两页，按修订 33 的规则解析（续页无表头时按修订 32 沿用上一页表头），“前页末笔余额＋后页首笔金额≠后页首笔余额”。后页首笔与前页末笔重复时改看后页第二笔。以下情况不处理：任一页被人工改过；任一页没有解析出交易；两页页内相邻交易过半数接不上（如倒序流水）。每份材料每次最多处理前 5 处。
- 重读：先读后页首笔及其上方，仍接不上再读前页末笔及其下方。每次先在转正整页图上定位该笔，再取整页宽、至多 40% 页高（另加上下各 3% 余量）裁图重抄，提示词同修订 33。每处最多 4 次模型调用。转正角度取本次服务运行期间版面分析测得的值，服务重启后未知，按不旋转处理。
- 候选：首笔或末笔与重抄行的日期时间相同，且金额、余额只有一项不同时，为改值；其余在首笔之前或末笔之后、原识别中没有的重抄行为补行。末笔之后的补行放在其附言行之后、合计行之前，只支持 Markdown 和 HTML 表格，纯文本页不补。
- 采用：至多 4 处改动的组合，或全部补行一次补回；须使这处余额接上，两页页内断开处和核验提示（同修订 33 的三类）都不增加。改动最少的优先。没有这样的组合时不改正文。
- 写回：两页一起写。其间任一页已被人工修改、重新识别或取消时都不写，结果记为 `conflict`。被改的页 `model_text`、`text` 同时更新，`version` 加 1，页标签追加“（跨页复核修正：补漏行 日期格；日期格 金额 旧→新 …）”，最多列 3 处。复核出错不影响识别结果。
- 审计：最后一页的 `recognize_done`（或 `recognize_failed`）明细增加 `boundary_recheck` 数组，每处一项：`kind`（`statement_boundary`）、`pages`、`breaks`（本次发现的断开处总数）、`reads`、`applied`（同修订 33，另加 `page`）、`result`、`reason`、`model`、`ms`。
- 同时修正修订 33 的两个问题：同一处连续漏多笔时，补行顺序颠倒而无法采用；只有日期没有时间的流水，日期格与页眉起止日期相同时会找错行。

## 修订 35　收入、支出分列的流水（2026-12-21）

- 适用：表头按修订 32 归类后有收入（贷方）或支出（借方）列，而没有单列的交易金额。不新增接口和设置项。表头一格同时含收入类和支出类字样（如“收入/支出金额”）而不含余额、对方时，归为带符号的交易金额。
- 合并（修订 32）：按列读，交易金额＝收入－支出绝对值。以下情况视为错列，不按列读：收入、支出同时有非零金额；表格行比表头少一格且余额格不是两位小数金额。纯文本行只有收入、支出、余额三格都印有金额时才按列读。
- 不按列读时：行内恰有三个金额且收入、支出至少一个为 0，按表头顺序对应三列；否则取前两个金额作本笔金额和余额，方向由上一笔余额判断（加得上为收入，减得上为支出）。没有上一笔或两个方向都接不上的，暂计为收入，核对说明注“收入、支出未能区分，暂计为收入”。
- 单元格拆分：行首、行尾各只去一个竖线，HTML 行尾连续空单元格不再丢失。
- 核验（余额、笔数、合计）：收支分列的流水按上述规则读，续页沿用上一页表头（页码不连续或上一页不是 `done` 时不沿用）。有表头且日期带分隔符（如 `2024-05-01`）的流水也参加核验，此前不核。带“交易金额”列、日期为纯数字的，规则不变。
- 局部复核（修订 33、34）：同样适用于收支分列。重抄提示词在列名后加“收入、支出（贷方、借方）分列的，金额写在原来所在的列，另一列留空，不要移位。”金额候选把收入、支出两格一起替换，因此金额读对但写错列的也能纠正；重抄行自身错列时不作为金额候选。`applied` 的 `before`、`after` 写作“支出 50.00”“收入 50.00”。补行的列数取本行与表头中较大者。
- 两行表头和“借贷标志”列见修订 36。

## 修订 36　流水的两行表头与借贷标志列（2026-12-21）

- 适用范围同修订 35（合并、核验、页内与跨页局部复核），不新增接口和设置项。
- 两行表头：上一行认作表头且含交易金额类列（如“发生额”），紧接的下一行（中间可有 Markdown 分隔行）同时含收入类和支出类列名（含单字“借”“贷”“收”“支”）时，合成一行表头，之后按收支分列读。两行列数相同且位置对齐时逐列合并；否则下一行须恰为两个列名，直接替换上一行的“发生额”一列（其后紧跟一个空格子的一并占用）。下一行只有附言、对方账号等名称的，仍按修订 32 作为续行列名。
- HTML 表头的 `colspan`、`rowspan`：第一笔交易之前的各行按合并范围补空格子后再读。交易行中的合并单元格不处理。
- 方向列：列名去掉括号内容后为“借贷、收支、收付、存取”（可带斜杠，可加“交易”前缀及“标志、标识、标记、方向、别、类型、符号”后缀）、“借或贷”、“方向”、“交易方向”、“D/C”、“DR/CR”及其倒序的，归为方向列；“收入/支出”一列在另有金额列时也归为方向列。含“余额”和“方向”的列名（余额方向）不归类。
- 方向取值：借、借方、支、支出、付、付出、取、支取、出、转出、D、DR、- 为支出；贷、贷方、收、收入、存、存入、入、进、转入、C、CR、+ 为收入。金额自带负号的以负号为准。方向为空或认不出时，按上一笔余额判断（同修订 35）。方向列不再单独输出，体现在收入、支出两列。
- 方向与余额矛盾时不自行改判，照常提示余额不连续。局部复核时重抄提示词加“表示收支方向的列（如借贷标志）照原样抄写，不要遗漏。”，候选改动把方向和金额两格一起替换；`applied` 的 `before`、`after` 写作“借 50.00”“贷 50.00”。

## 修订 37　流水的红字冲正（2026-12-21）

- 适用于收支分列（修订 35）和有借贷标志列（修订 36）的流水，不新增接口和设置项。单列带符号交易金额、没有方向列的流水看不出原属哪一栏，仍按正负号分收支。
- 收入（贷方）为负数：减少余额，按收入冲正。支出（借方）为负数有两种印法：支出本来就印负号，或红字冲正。按上一笔余额判断，减得上为支出，加得上为支出冲正。
- 没有上一笔余额，或两个方向都接不上时：该材料别处有印正数的支出，按冲正；支出都印负数（不止一笔），按支出；只此一笔的，暂按支出计，核对说明注“支出为负数，可能是冲正，暂按支出计”。这一步只用于合并，页面核验和局部复核中方向保持未定。
- 输出：冲正留在原来的一栏，写负数（如支出 `-50.00`），核对说明加“红字冲正”。`income_count`、`expense_count` 按所在栏计笔数，`income_total`、`expense_total` 为抵减冲正后的净额；页面核验的笔数、合计同此口径。
- 纯文本页丢了空格子、分不清哪一栏时：金额为负而余额增加的归支出冲正，金额为负而余额减少的归支出。
- 局部复核：收入格、支出格（或标志、金额格）的内容逐格比对，`-50.00` 与 `50.00` 视为不同，漏读的负号可以改回。
- 只认负号（含全角），不凭字体颜色、括号或摘要文字判断冲正。

## 修订 38　导出 Excel（2026-12-21）

### 接口

- 新增 `GET /documents/{id}/workbook`，权限同 `GET /documents/{id}`（本人或管理员）。按各页当前正文生成 xlsx 并直接返回文件（`application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`），不改正文、不写审计；只在取数时持有数据库锁。
- `POST /documents/{id}/export` 的 `format` 增加 `xlsx`，由工作台下载成功后登记。
- 只用 Python 标准库生成（`server/workbook.py` 写文件，`server/excel_export.py` 组织内容），不新增第三方包。

### 工作表

- 银行流水（类别编码 `bank_statement`）合并出交易时：“流水明细”，列与修订 32 的合并结果相同，首行冻结、带筛选；“余额不连续”的行加红底，核对说明另有内容的行加黄底。“说明”表附笔数、收支合计、起止日期、期初期末余额、不连续处数和可能漏笔页数。合并不出交易时按其他材料处理。
- 其他材料：每个表格一张工作表，名为“第N页”，同页多个表格时为“第N页-序号”。保留 `colspan`、`rowspan` 合并单元格；表头加底色并冻结。有两个以上表格时，最前面加“目录”（工作表、页码、表格前的文字、行数、列数），点击可跳转。表格以外的文字按页、按行放在“表格外文字”；没有表格时该表名为“全文”。跨页的表格见修订 47。
- 页面核验提示（`check_` 开头）中点到的报表项目，其所在行加黄底，按完整项目名匹配，只标提示所在页。
- 有提示时加“核验提示”（页码、提示）。最后一张为“说明”：材料、类别、页数、未完整识别的页、人工核对状态、导出时间。

### 单元格类型

- 金额和小数、带千分位的数、百分比、带 ¥￥$ 的金额写成数字，显示格式保持原来的小数位、千分位和符号；括号括起且带千分位或小数的为负数。
- 日期：`YYYY-MM-DD`、`YYYY/M/D`、`YYYY.M.D`、`YYYY年M月D日`，以及“日期”列的 `YYYYMMDD`，写成日期。不合法的和 1900-03-01 之前的保留文本。
- 以下保留文本：有前导零的；超过 15 位有效数字的；不带千分位且超过 9 位的整数；表头或左侧标签含号、编码、代码、邮编、电话、手机、证件、日期、时间、年份、年度，且不含额、数、价、值、合计的列中的整数；格式不规范的（如 `1,23.00`）；算式、区间等其他内容。流水明细除日期、收入、支出、余额、页码外都为文本。
- 不写公式。以 `=`、`+`、`-`、`@` 开头的文字按文本写入，不会执行。单格文字最长 32767 字，超出截断。

### 工作台

- 结果工具栏的“下载结果”点击后展开文件类型列表，每项为图标、名称和一行用途说明，依次为 Excel 表格（.xlsx）、流水明细 CSV（.csv，仅可合并流水明细的材料）、纯文本 TXT（.txt）、JSON 数据（.json）。示例材料只有纯文本和 JSON。点列表外或按 Esc 收起。下载格式只看所选类型，不再随“文档解析 / JSON”页签变化；修订 32 的单独按钮取消，并入此列表。
- 选 Excel 时先保存未存的修改；流水显示与修订 32 相同的确认说明，其他材料有核验提示时先确认。文件名为 `原文件名_识别结果.xlsx`。

## 修订 39　红章遮挡处的表格重读（2026-12-21）

实测（盖有红色公章的资产负债表）：公章压住的 7 行，版面分析把行次、年初数、期末数并成一格，漏掉合计的年初数，并把负债合计的金额错填到其他长期负债。修订 29 的三种增强图均不能读对，只取图像红色通道（红章接近白底，黑色字迹不变）后，同一模型读出的这几行与原图一致。

### 触发

- 仅用于版面分析服务（`paddlex_layout`），模拟模式不触发；`table_retry_limit` 为 0 时关闭，不新增设置项。在修订 29 之后、局部复核（修订 30）之前执行，每页最多一次。
- 同时满足：本页状态为 `done` 且有金额；表格有异常；页面有成片红色（缩至 800 像素后，红色分量比绿、蓝都高 40 以上的像素占 0.2% 以上）。
- 表格异常指：横向合并却为空或只有一个数的单元格（`gaps`）；财务报表另计单页勾稽不符、明细加总不符、重复项目的处数（`issues`）。

### 采用

- 重读结果须状态为 `done`，两类异常都不增加且合计减少，关键字段不减少。异常处数中 `issues` 没有减少的，金额个数须增加（找回了丢失的金额）；`issues` 减少的，金额个数不得减少。
- 红色字迹（如红字负数）会随红章一起变淡。原有的非零金额在重读结果中找不到时，只有财务报表勾稽可执行、且重读后没有任何异常才采用。
- 不满足或调用出错时保留原结果。采用时正文与定位都取自重读；原结果中的印章文字（及定位）接到末尾。页标签追加“（红章遮挡处识别有误，已改用淡化红章的图重读）”。
- 淡化红章的图只发给模型，不写入存储。
- `recognize_done` 审计明细增加 `stamp_retry`：`before`、`after`（异常数、金额个数等）、`chosen`（`stamp` 或 `original`）、`missing`（找不到的原有金额数）、`reason`、`ms`，出错时另有 `error`。

### 期间名称

- 财务报表提示和局部复核原先一律把第一列金额称为期末、第二列称为期初。改为按表头判断：期末、年末写作“期末”，期初写作“期初”，年初写作“年初”，其余（如本月数、本年累计数）用原列名；续页没有表头时沿用上一页，都没有时仍为期末、期初。
- 货币资金与现金流量表的一致性提示按表头取期末那一列。
- 局部复核的 `applied` 增加 `period`；表头不是期末、期初顺序时，重读提示词按原表列名和次序书写。

## 修订 40　下载时选择保存位置（2026-12-21）

- 工作台的 Excel、流水明细、纯文本、JSON，以及设置页的审计记录 CSV，下载时先弹出系统“另存为”窗口，由用户选择文件夹和文件名；浏览器会记住上次的文件夹。
- 依赖浏览器的 `showSaveFilePicker`（Chrome、Edge 86 以上），且只在 HTTPS 或本机地址（localhost、127.0.0.1）下可用。其他情况按普通下载保存到浏览器的下载文件夹，并在提示中说明；此时可在浏览器设置中打开“下载前询问每个文件的保存位置”达到同样效果。
- 取消选择时不下载、不登记导出。写入失败（如同名文件正在 Excel 中打开）时提示原因，不登记导出。
- 生成文件较久、浏览器不再允许直接弹窗时，先提示“文件已准备好”，确认后再选择位置。

## 修订 41　多份材料合并导出 Excel（2026-12-21）

### 接口

三个接口都只接受 2 份以上、不重复的材料，权限同 `GET /documents/{id}`（本人或管理员），任何一份不符合即整体拒绝：

- `GET /documents/merge?ids=1,2`：导出前的提醒，返回 `merge.documents`，每份含 `id`、`name`、`reviewed`、`notes`（疑点数）、`incomplete`（有未完整识别的页）、`transactions`（流水交易笔数）、`repeats`（疑似重复笔数）。
- `GET /documents/workbook?ids=1,2`：按所给次序生成 xlsx 并返回文件，不写审计。
- `POST /documents/export`，请求体 `{ids:[1,2]}`：保存成功后登记。每份材料 `export_count` 加一，并各写一条 `export` 审计，明细为 `format:"xlsx"`、`masked:false`、`merged`（合并份数）。
- 错误：少于 2 份或有重复 400 `BAD_REQUEST`；超过份数上限或合计超过 2000 页 413 `TOO_LARGE`；有已删除或无权查看的 404 `NOT_FOUND`；有未上传完或正在识别的 409 `NOT_READY`。
- 新增运行参数 `export_merge_limit`（配额组，2–100，默认 20），并在 `GET /auth/me` 的 `limits` 中返回。

### 工作表

- “材料清单”：每份一行，含类别、页数、人工核对、疑点数、未完整识别的页、内容所在工作表（可跳转）；流水另有交易笔数、起止日期、期初期末余额、收支合计、疑似重复笔数。
- “流水汇总”：合并得出交易的银行流水并成一张表，首列为来源文件，其余列按列名对齐，单元格类型和底色同修订 38。余额是否连续只在同一份材料内核对。
- 重复：不同材料中日期、收支金额、余额都相同的交易（双方都有时间的，时间也须相同），在后一份的“重复提示”列注明与哪份第几页重复并加黄底；不删除。筛选该列为空后求和，即不重复计算。
- 其他材料：每个表格一张工作表，名为“序号.文件名 第N页”，规则同修订 38，不跨材料并表。表格多于一个时另有“表格目录”。表格以外的文字合在“表格外文字”，提示合在“核验提示”，都有来源文件列。
- 文件名相同的材料，来源文件后加“（序号 N）”区分。

### 工作台材料列表

- 每份材料的类型图标下方有勾选框，按住 Shift 可连选；示例材料没有，识别未完成的不能勾选。勾选在切换页签、搜索和刷新列表后保留。
- 勾选后列表底部出现“已选 N 份、清空、合并导出”，满 2 份可导出；导出前先保存未存的修改。提醒、文件名和保存方式同历史记录页。窄屏不提供。

### 历史记录页

- 材料列前加勾选框，表头可全选本页；换页、改筛选条件后勾选保留。识别未完成的不能勾选。勾选后窗口底部出现操作条，满 2 份可合并导出。手机卡片列表不提供。
- 有未核对、有疑点、未完整识别或疑似重复的，先提示再导出。文件名为 `合并导出_N份_YYYYMMDD.xlsx`，保存方式同修订 40。

## 修订 42　材料列表宽度可拖动（2026-12-21）

- 工作台材料列表与原件预览之间的分隔线可左右拖动，也可用左右方向键调整；最窄 180 像素，最宽为工作台的一半。双击恢复默认的 218 像素。
- 宽度保存在本机浏览器，下次打开沿用。窄屏（760 像素以下）上下排列时不提供。

## 修订 43　原件与文本宽度可拖动（2026-12-21）

- 工作台原件预览与识别文本之间的分隔线可左右拖动，也可用左右方向键调整；默认各一半，双击恢复。原件最窄 320 像素，文本最窄 440 像素；两栏总宽放不下时各不小于一半。
- 按占两栏总宽的百分比保存在本机浏览器，调整材料列表或窗口宽度后比例不变。窄屏（760 像素以下）不提供。

## 修订 44　首页去掉保留期提示（2026-12-21）

- 首页上传区下方不再显示“文件上传至行内服务器识别，原件保留 N 天”。保留天数的设置和到期清理不变。

## 修订 45　流水账户信息提取（2026-12-21）

### 提取

- 银行流水类材料，从每页交易明细之前的页眉读取：户名、账号、开户行、币种、起止日期，以及标题或印章里的银行名称（出具银行，不等同于开户行）。按当前正文计算，不改正文、不入库；读不到的为空串。
- 标签和值可以在同一行、上下两行，或在表格的左右、上下格。对方、收款人、付款人等的账号和户名不算。账号去掉空格，星号遮盖的保留星号。
- 各页取多数一致的写法。户名、账号、币种、起止日期与多数页不同的，提示页码和读到的值（可能识别有误或含多个账户）。各页起止日期各不相同、没有多数的，取最早到最晚。
- 有交易的日期不在起止日期内的，提示笔数和第一笔日期。

### 接口

- `account` 对象：`name`、`number`、`bank`、`issuer`、`currency`、`start`、`end`（日期为 YYYY-MM-DD）、`notes`（每项 `page`、`message`）。
- 流水类材料的详情（`GET /documents/{id}` 等返回完整材料的接口）增加 `account`，不含交易日期的提示；`GET /documents/{id}/ledger` 的 `ledger` 增加 `account`，含该提示。
- `GET /documents/merge` 增加 `merge.accounts`，每个账户含 `name`、`number`、`currency`、`documents`（材料 id，按日期排序）、`notes`（衔接提示）。

### 展示与导出

- 工作台标题下的信息行显示户名、账号、银行、币种和起止日期；有不一致时变色并注明处数，悬停看全文。下载 Excel 或流水明细前的确认框同样列出。
- 单份 Excel：“说明”表列出账户信息，不一致的写入“核验提示”。
- 合并 Excel：新增“账户汇总”表，“流水汇总”在来源文件后增加户名、账号两列。
- 账户汇总按账号归组：账号相同（遮盖的按未遮盖的位数核对）且币种不冲突的为一个账户；没读到账号的各自一行，不猜测归属。收支合计和笔数扣除同一账户内各份之间疑似重复的交易，与其他账户重复的不扣。期初余额加收入减支出不等于期末余额的给出提示。
- 同一账户的材料按日期排序后逐份核对：日期不重叠时，前一份期末余额须等于后一份期初余额，不等的提示中间可能缺流水；日期重叠的只提示重叠。同账号户名不同的也提示。

## 修订 46　重复上传提醒（2026-12-21）

- 首页选好文件后、上传之前，按整个文件内容（SHA-256）检查本人是否传过，改了文件名也能查出。只看本人未删除的材料，不提示他人传过；原件没传上来的不算，已按保留期清理原件的仍算。
- 有重复时弹窗列出每份的上传时间、类别、识别和核对状态、传过几次，由用户选择：取消；仍然上传（多份时为全部重新上传）；打开已有材料（所选文件全部重复时）或只传其余几份。同一次选了内容相同的文件，也按重复列出。
- 只提醒，不强制。读取文件或查询出错时直接上传，不提示。
- 本修订之前上传的材料没有记录文件内容，查不出重复。

### 接口

- `POST /documents/duplicates`，请求体 `{hashes:[...]}`（1–500 个，64 位小写十六进制，否则 400）。返回 `duplicates`，只含有重复的，每项 `sha256`、`count`（传过几份）、`document`（最近一份的 `id`、`name`、`category`、`page_count`、`review_status`、`created_at`、`recognition`）。
- `POST /documents` 增加可选 `file_sha256`。整份上传的 PDF 由服务器按收到的文件重新计算并覆盖。
- 数据库版本 14：`documents` 增加可空列 `file_sha256` 及索引 `(user_id, file_sha256)`。升级后不能退回旧版程序，升级前请备份。

## 修订 47　普通表格跨页合并（2026-12-21）

- 适用于流水明细以外的表格，单份和合并导出 Excel 时生效。只影响导出，不改正文，工作台、TXT、JSON 和各页核验不变；不新增接口和设置项。
- 相邻两页，前一页最后一个表与后一页第一个表同时满足以下各项时接成一个，可连续接多页：
  - 页码相连，两页都已完整识别，列数相同；前一页的表不是以“合计”“总计”行结束。
  - 两表之间只有页码、印章或二维码标注、“续表”之类的字样，以及页眉页脚。页眉页脚指相邻那页也有的行，或在至少 3 页且三分之一以上的页里出现的行；编号或日期不同的不算同一行。有其他文字（新标题、附注等）的不接。
  - 后一页重复了全部表头行；或没有表头，但第一行与上页各列的内容类型相符（数字对数字、文字对文字、带小数的金额不接整数）且至少有一列是数字，或有“续表”字样。上页的表自己没有表头时，只认重复的第一行。
- 重复的表头去掉。表头后又重印了表开头若干行数据的，这些行必须逐格完全相同，也去掉，并在目录备注行数。跨页被拆成两半的一行不拼接，仍为两行。
- 接成的表名为“第13-14页”，同页有多个表时加起始页的序号；最右加“原件页码”列，注明每行来自哪一页。目录（合并导出为“表格目录”）增加“备注”列，写明跨页合并；只有一个表但有跨页合并时也出目录。
- 拿不准的一律不接，仍各占一张工作表。整页无表头的登记表、申请表（每页列数常不同）不接。

## 修订 48　表格合计核对（2026-12-21）

- 银行流水以外的材料，对带“合计”（或“总计”）行的表格核对各行明细之和是否等于合计，单页的表和跨页的表都核。跨页的表按修订 47 接起来核，重复的表头和重印的数据行不重复计。三大报表的分段合计仍按修订 31 核。
- 逐列核对，精确到原件的小数位。比例、单价、日期、年限、账龄、期限、编号、行次等相加没有意义的列不核；列中有读不成数的单元格、合计为空或明细全空的不核。空格和横线记零，括号括起的为负数，“减：”开头的行相减。
- “其中：”行不计入；其后没标注的下属明细按修订 31 的办法试着剔除 1–3 行，相符即不提示。各行有的带“一、二、”编号时，只加带编号的行相符也不提示。
- 以下不核：没有表头的表；有多行合计，或明细里有小计、净额、净值、余额之类汇总行的表；所跨各页有未完整识别的；可能是上一页某表的后半截却没能接上的。
- 不符时在合计所在页报 `check_footing`：“第 13 页、第 14 页：「表格前的文字」明细之和与合计不符：列名 X ≠ Y（差 Z），请核对明细金额或是否漏行”。最多列 3 列。不一定是识别错误，原件本身加总不符的也会提示。提示用于工作台、对外接口、Excel 的“核验提示”表和导出前确认，不改正文，不触发重识别。
- 由参数 `financial_check` 一并控制，名称改为“自动核验财务报表勾稽关系和各类表格的合计”。
- 多行表头中含日期（如“2024.12.31”下分账面余额、跌价准备）的，按表头处理，导出 Excel 的表头底色和冻结随之调整。
