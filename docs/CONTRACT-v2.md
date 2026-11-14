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

`login`、`login_failed`、`logout`、`password_change`、`user_create`、`user_update`、`password_reset`、`settings_update`、`batch_open`、`batch_close`、`document_create`、`page_upload`、`recognize_done`、`recognize_failed`、`retry`、`cancel`、`region_recognize`、`text_edit`、`text_restore`、`page_reorder`、`fields_update`、`category_change`、`review_confirm`、`review_reset`、`export`、`document_delete`、`view_history_document`、`image_purge`（系统动作，user 为空）、`backup`。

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
    - 模型（group=`model`）：`api_url`（仅 http/https，最长 500）、`model`（1–100 字）、`api_key`（只写，见下）、`prompt`（1–500 字，默认 `OCR:`）、`max_tokens`（256–32768，默认 4096）、`timeout_seconds`（10–1800，默认 180）、`upstream_retries`（0–5，默认 1）、`max_concurrency`（1–16，默认 2）、`max_region_concurrency`（1–8，默认 1）。
    - 页图（group=`image`）：`pdf_long_edge`（1000–4000 像素，默认 2000，PDF 页渲染后长边）、`image_long_edge`（1000–4096，默认 2560，图片缩放后长边）、`max_image_bytes`（1–50 MB，默认 15 MB）、`max_file_bytes`（1–500 MB，默认 50 MB）、`max_pages`（1–1000，默认 100）。
    - 配额（group=`quota`）：`max_documents_per_batch`（1–5000）、`max_pages_per_batch`（1–50000）、`min_free_disk_mb`（100–1048576）。
    - 账号与保留（group=`account`）：`image_retention_days`、`session_idle_minutes`（范围同前）、`password_min_length`（6–64，默认 8）、`password_require_mix`（布尔，默认 true，要求同时含字母和数字）。
  - **`PUT /admin/settings`**：`{values:{key:value,...}, reset:[key,...]}`，可只传改动项；`reset` 中的项删除界面保存值、回落到配置文件或默认值。任一项类型或范围不符整体 400（`error.details.key` 指出首个出错项），不部分生效；改 `source='env'` 的项返回 400。保存后立即生效：新请求、新入队页、新会话按新值执行；正在调用模型的页沿用旧值。`max_concurrency` 下调时不打断进行中的页，只限制新开始的页数。
  - **`api_key`**：GET 只返回 `{value:null, configured:bool}`，从不回显密钥；PUT 传非空字符串为更新，`reset` 为清除并回落到配置文件。日志、审计、错误信息不得出现密钥。
  - **测试连接** `POST /admin/settings/test-model`：请求体可带未保存的 `values`（与当前生效值合并后测试，不保存），用一张 1×1 PNG 和 `max_tokens=1`、超时不超过 10 秒调用模型，返回 `{ok:true,result:{passed:bool,code?,latency_ms}}`；同一时间最多 1 个测试请求，否则 429 `BUSY`；模拟模式直接返回 passed=true。记审计 `settings_test_model`（detail 只含 passed、code）。
  - **审计** `settings_update`：detail 为 `{changes:[{key,old,new}],reset:[key]}`，`api_key` 的 old/new 一律写 `"***"`。
  - **前端获取**：`GET /auth/me` 的 `settings.limits` 增加 `pdf_long_edge`、`image_long_edge`，并含 `password_min_length`、`password_require_mix`；前端渲染与改密校验按这些值执行，不再写死。
  - 改密、建号、`manage.py` 设密码统一按当前生效的密码策略校验。
