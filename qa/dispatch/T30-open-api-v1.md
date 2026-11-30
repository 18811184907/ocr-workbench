# T30 对外接口第一期：接口密钥、提交与取结果、限流与 IP 限定

工作目录 `e:/大模型/OCR/ocr-app`。先读 AGENTS.md、`docs/plans/2026-11-29-open-api.md`（已获使用者确认，按其第七节默认值执行）、`docs/CONTRACT-v2.md` 至修订 18。基线是提交 `124271a`。未跟踪的 `docs/figures/` 别碰。

不要向任何人提问；遇到取舍按方案默认值和下面的要求自行决定，并记「裁决」行。

## 目标

行内其他系统用管理员发放的接口密钥调用 `/api/v1/`：提交一份材料（图片），拿任务号，等待或查询识别结果。接口任务复用现有材料、页面、识别队列、模型配置和智能分类，不另建识别链路。

## 要做的

### 后端

1. **数据**（schema_version 6 → 7，SQLite 与 MySQL 都迁移，MySQL DDL 能容忍重复执行；`server/manage.py` 表清单与版本检查同步）：
   - 新表 `api_clients`：`id, name`（唯一，1–50 字）`, key_id`（密钥中的公开编号，唯一）`, key_hash`（SHA-256 hex）`, prev_key_hash, prev_key_expires_at`（换密钥后旧密钥过渡 24 小时）`, user_id`（内部账号）`, allowed_ips`（TEXT，IP 或网段，逗号/换行分隔，空表示不限）`, rate_per_minute`（默认 60）`, daily_pages`（默认 2000）`, max_inflight_pages`（默认 0，表示取「页识别并发」的一半，至少 1）`, expires_at`（可空）`, enabled, note, created_at, updated_at, last_used_at`。
   - 新表 `api_usage(client_id, day, requests, pages, failures)`，主键 (client_id, day)，用 `db.upsert` 累加。
   - `documents` 加列 `api_client_id`（可空）、`external_id`（可空，≤100 字），(api_client_id, external_id) 唯一。
   - `users` 加列 `kind`（`person` 默认、`service`）。不要改 role 的 CHECK 约束：内部账号 role 用 `operator`、kind 用 `service`，password_hash 写一个不可能通过校验的值。
2. **内部账号**：每个调用方建调用方时自动建一个 kind=service 的账号（用户名 `api-<key_id>`，显示名「接口：<系统名>」）。service 账号不能用密码登录（与密码错误返回相同的 401，不暴露存在），不出现在 `/api/admin/users`，不计入运行状态的用户数，不参与 LAST_ADMIN 判断。它的材料放在它自己的 open 作业里；作业按自然日轮换：提交时若 open 作业不是今天建的，先结束它再新开（不取消其中未完成的页，结束时有 queued/recognizing 也照常结束，只改状态）。service 账号不受「每人每日材料数/页数上限」约束，改受调用方的 daily_pages 约束；磁盘最小可用空间检查照常。
3. **鉴权**（`server/app.py` 与新建 `server/api_v1.py` 等，只用标准库）：
   - 密钥格式 `ocrk_<key_id>_<secret>`，key_id 8 位小写十六进制，secret 用 `secrets.token_urlsafe(32)`。请求头 `Authorization: Bearer <密钥>`。按 key_id 查调用方，`hmac.compare_digest` 比较摘要；也接受未过期的 prev_key_hash。
   - `/api/v1/*` 只认 Bearer，不读 Cookie，不要求 `X-OCR-Request`。其余 `/api/*` 行为完全不变（仍不接受 Bearer）。
   - 失败一律 401 `API_KEY_INVALID`（缺失、格式错、错误、停用、过期不区分）。来源 IP 不在 allowed_ips 返回 403 `IP_NOT_ALLOWED`；取 IP 沿用现有 `trusted_proxy` 规则；用标准库 `ipaddress` 解析，非法条目在保存时就拒绝。
   - 应用日志不记 Authorization；日志里的用户名记 `api:<系统名>`。
   - 每分钟请求数用内存滑动窗口（线程安全），超限 429 `RATE_LIMITED`，带 `Retry-After` 秒数。每日页数按 api_usage 当日 pages 判断，提交会超过时 429。
4. **接口**（路由加进白名单表，路径前缀 `/api/v1/`）：
   - `POST /jobs`：JSON `{name, external_id?, category?, pages:[{mime, data(Base64)}]}`；或单页直传：请求体为图片字节、`Content-Type: image/jpeg|png|webp`，`name`、`external_id`、`category` 走查询串。校验沿用现有：页数上限、单页大小上限、文件总大小上限、魔数与类型一致；Base64 无效 400。请求体上限要能容纳 Base64 膨胀后的最大合法请求，但不得放开到无限制。category 为启用类别名、`智能识别` 或省略（省略同「不指定类别」）。external_id 已存在则直接返回原任务（200，不重复建，不计页数）。建材料和存页沿用现有代码路径，页面入队规则不变（智能识别时先分类后入队）。返回 `{ok, job}`。
   - `GET /jobs/{id}`：`?wait=0..30` 秒，任务未结束时等到结束或超时再返回（轮询数据库即可，间隔 ≤0.5 秒；每个调用方同时等待的请求最多 10 个，超出时不等待直接返回当前状态）。
   - `GET /jobs?external_id=…`：按业务流水号查，返回 `{ok, job}` 或 404。
   - `POST /jobs/{id}/cancel`、`DELETE /jobs/{id}`：沿用现有取消与软删除逻辑。
   - `GET /categories`：启用类别 `{id,name,description}`。
   - 只能访问本调用方的任务，否则 404 `NOT_FOUND`。
   - `job = {id, external_id, name, status, category, classification:{source, p, candidates}, pages:[{page_no,status,text,error_code,error_message}], text, created_at, finished_at}`。status 取值与判定见方案 4.4（queued、classifying、running、done、partial、failed、cancelled）；`text` 为各页文本按页序以空行连接；finished_at 为最后一页结束时间，未结束为 null。
5. **智能识别把握不足**：接口提交的材料（documents.api_client_id 非空）在分类结果低于阈值或分类失败时不进入 awaiting，直接按 use_default 路径处理（category「未分类」、source `fallback`、用当前启用模型入队），classify_result 保留候选，job.classification 返回 candidates 与第一名 p。网页材料行为不变。
6. **同时识别页数**：识别队列取下一页时，若该页属于某调用方且该调用方正在识别（recognizing）的页数已达上限，跳过它先处理其他页（不得丢页、不得饿死：没有其他可处理的页时等待）。上限为 max_inflight_pages，0 表示 max(1, 页识别并发 // 2)。改 `server/queue_worker.py` 时保持现有并发、取消、重启恢复行为。
7. **管理员接口**（`server/admin_api.py`，role=admin）：
   - `GET /api/admin/api-clients`：列表含今日 requests/pages/failures、last_used_at，不含任何密钥摘要。
   - `POST /api/admin/api-clients`：建调用方及内部账号，响应里一次性返回完整密钥 `api_key`。
   - `PUT /api/admin/api-clients/{id}`：改 name、allowed_ips、rate_per_minute（1–6000）、daily_pages（1–1000000）、max_inflight_pages（0–16）、expires_at、enabled、note。停用后立即拒绝调用。
   - `POST /api/admin/api-clients/{id}/rotate`：生成新密钥一次性返回，旧密钥 24 小时后失效。
   - `GET /api/documents` 管理员可加 `api_client_id` 过滤；返回项加 `api_client`（系统名或 null）。
8. **审计**：`api_client_create`、`api_client_update`、`api_key_rotate`、`api_job_create`、`api_job_cancel`、`api_job_delete`。接口调用的 user 记内部账号。detail 不记密钥、Base64、识别文本。查询类请求不记审计（只累加 api_usage.requests）。失败（4xx/5xx）累加 failures。

### 前端

9. 设置里新增「对外接口」页签（新模块 `web/management-api-clients.js`，写法参照 `web/management-categories.js`，挂在 `web/management-admin.js`）：列表（系统名、状态、今日调用/页数/失败、最近调用）；新建/编辑表单（字段同上，允许 IP 用多行文本框）；新建与换密钥后用一个只显示一次的对话区展示密钥，带「复制」按钮和「关闭后无法再次查看」提示；停用/启用。表单控件 name 加 `api_` 前缀避免与已有测试冲突。图标用 `web/responsive.css` 里已有的图标字形方式，选一个合适的（如 plug/api），没有就复用已有字形。
10. 管理员历史查询加「来源」筛选（全部、网页、各调用方），列表显示调用方名称。
11. 改过的 css/js 在 `web/index.html` 的 `?v=` 升到 `20261130a`。一律 textContent。

### 文档与示例

12. 新建 `docs/API-v1.md`：写给调用方开发人员看的接口说明（中文），含鉴权、全部接口、job 结构、状态、错误码、限流、curl 示例与 Python 示例。
13. 新建 `qa/api/example_client.py`：标准库 urllib 写的示例与自检脚本，`--base http://127.0.0.1:8765 --key <密钥> --image a.png [--category 智能识别] [--wait 30]`，提交后等待并打印结果。
14. `docs/CONTRACT-v2.md` 追加修订 19。

## 完成定义

- `python -m unittest discover -s server/tests` 全部通过；新增测试至少覆盖：密钥校验（正确、错误、停用、过期、换密钥后旧钥 24 小时内可用之后失效、Cookie 对 v1 无效、Bearer 对旧接口无效）、IP 限定（单 IP、网段、经代理）、每分钟限流与 Retry-After、每日页数、JSON 与单页直传两种提交、Base64 非法与魔数不符、external_id 幂等、wait 等待到完成、跨调用方 404、智能识别低于阈值自动 fallback 且网页材料仍 awaiting、同时识别页数上限下不丢页、service 账号不能登录且不出现在用户列表、作业按日轮换、审计与 api_usage 计数、审计不含密钥与识别文本。
- 数据层改动两种后端都要能过：MySQL 测试库沙箱里连不上时写明交 Claude 运行。
- `node web/tests/verify.cjs` 通过；`web/tests/e2e-mobile.cjs` 等写死页签数量的断言同步并在结果里列出。
- 浏览器 e2e：新建 `web/tests/e2e-api.cjs` 并在 `web/tests/e2e-prototype.cjs` 末尾调用：管理员建调用方并拿到密钥 → 用 Node 的 http 带密钥提交 mock 图片 → wait 拿到 done → 管理员页看到今日调用数 → 换密钥后新钥可用 → 停用后 401。截图 `api-clients-1536x900.png`（存 `web/tests/screenshots/proto`）。沙箱起不了浏览器时写明交 Claude 运行；e2e 固定端口 8801/9251，不要动 8765 的演示服务器。

## 产出与回话

- 每 3 步写 `qa/dispatch/T30-open-api-v1.progress.md`；自定取舍记「裁决：决定；理由；错了代价」。
- 结果写到 `--out` 指定文件：结论、改动文件:行号、新增接口与字段、测试命令与结果、未验证项、改过的旧断言及理由。不贴源码。

## 文件归属

可改：`server/`（`server/_vendor/` 除外）、`web/*.js`、`web/*.css`、`web/index.html`、`web/tests/`、`docs/CONTRACT-v2.md`、`docs/API-v1.md`、`qa/api/`、`qa/dispatch/T30-*`。

禁碰：`server/_vendor/`、`web/vendor/`、`design/`、`config.json`、`.claude/`、`dist/`、`docs/figures/`、`docs/plans/`、`deploy/`。

## 边界

- 后端只用 Python 标准库并兼容 3.8；前端 classic script、Chrome/Edge 80+，不引第三方库。
- 不提交、不推送、不连非本机数据库、不访问外网。
- 所有文件 UTF-8 写入，不用 PowerShell 重定向写中文；写完自检无 `???`。
- 不要为了让测试通过而削弱已有断言。
