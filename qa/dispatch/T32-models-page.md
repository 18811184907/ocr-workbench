# T32 模型配置页重做：按用途选模型 + 每个模型可配超时与并发

工作目录 `e:/大模型/OCR/ocr-app`。先读 AGENTS.md、`docs/CONTRACT-v2.md`（至修订 21）。基线是当前工作区：T31（服务器拆分 PDF）和修订 21（分类模型单独配置）都已完成但未提交，在此之上改。**不要 git 提交**。未跟踪的 `docs/figures/` 别碰。

不要向任何人提问；遇到取舍自行决定，并记「裁决」行。

## 背景与目标

管理员要能在「设置 → 模型配置」页自由登记模型、按用途指派模型，必要参数都能在页面上配。现在的页面分「当前使用 / 其他模型 / 智能分类模型」三块，读起来零散；分类模型下拉框没套样式；输出上限、温度藏在「高级」里；超时和并发只有运行参数里的全局值，不能按模型设。现状截图：`web/tests/screenshots/proto/models-list-1536x900.png`、`models-add-1536x900.png`。

使用者已定：页面改为「用途在上、模型库在下」；每个模型新增两个参数：**超时秒数**、**并发上限**。

## 要做的

### 1. 后端：每个模型的超时与并发

- `model_profiles` 表加两列 `timeout_seconds`、`max_concurrency`，可为空，空表示沿用运行参数里的全局值。schema 升到 9，SQLite 与 MySQL 都要写迁移（沿用 `server/db.py` 现有迁移写法）。
- 校验：`timeout_seconds` 为整数 10–1800 或 null；`max_concurrency` 为整数 1–16 或 null。加进 `FIELDS` 与 `validate`。
- 默认模型（id 0，来自配置文件或环境变量）同样能设这两项，存为隐藏的运行设置 `builtin_timeout_seconds`、`builtin_max_concurrency`（null 表示沿用全局），不在「运行参数」页显示。环境变量设定的项照现有规则只读。
- `overlay` 时把模型自己的超时（非空时）覆盖全局 `timeout_seconds`，即识别和分类调用都用该模型的超时。
- 并发：全局 `max_concurrency` 仍是总上限；某模型设了 `max_concurrency` 时，同一时刻用该模型的请求（页识别、分类、区域识别都算）不超过此数，实际上限取两者较小值。**某模型满额时，队列里用其他模型的页要照常派发**，不能被它堵住。改设置后即时生效，不需重启。实现位置在 `server/queue_worker.py`（`DynamicSlots`、派发循环）和 `server/classify.py` 调用处，自行设计，记裁决。
- 列表接口 `GET /api/admin/models` 每项返回这两个字段（null 原样返回）。

### 2. 前端：页面重做（`web/management-models.js`、`web/management.css`）

整体浅色、简洁，参照交互原型 `design/prototype/` 现有设置页的卡片、表格、按钮、下拉框样式，所有 select 都要套用统一样式。

**顶部：用途**（两张并排卡片，窄屏上下排）
- 「识别用」：下拉选模型，选中即调用现有「设为当前使用」接口（选外部服务时先确认材料图片会发往该服务，沿用现有确认文案）。卡片里显示模型名称、模型名、内网/外部服务标签、超时与并发（空时写「沿用全局 180 秒」这类实际值）。
- 「分类用」：下拉第一项「跟随识别模型」，其余为各模型；沿用修订 21 的保存逻辑、外网确认、环境变量只读提示。说明文字一句：分类须用能按指令作答的通用视觉模型，PaddleOCR-VL 不能用于分类。
- 两张卡片等高，标题、说明、下拉框、参数行在两张卡片里水平对齐（说明文字行数不同也要对齐，说明区固定最小高度或卡片用 grid 行布局）。设计稿：`qa/dispatch/T32-mock.html`（使用者已确认，页面结构、分组、文案、对齐以它为准；示意数据如「类别：对公开户」按真实数据显示）。
- 下拉改动后直接保存（不再要单独的保存按钮），保存后 toast「已保存，立即生效」。

**下方：模型库**（表格，窄屏改卡片列表）
- 列：名称、模型名、接口（只显示主机名 + 内网/外部服务标签）、用途（标签：识别 / 分类 / 「类别：xx」——材料类别绑定了该模型时列出类别名，数据用现有类别接口）、操作（测试连接、编辑、删除）。
- 右上「新增模型」按钮。模拟模式提示条保留。
- 删除保护沿用现状：当前识别模型、分类模型不可删；被材料类别绑定的模型若后端已有保护则沿用，没有则补上 409 并在契约里写明。

**编辑：右侧抽屉**（新增和编辑共用，窄屏全屏）
- 分三组：
  - 基本：服务商预设、名称、协议、接口地址、模型名称、密钥（显示/隐藏）。
  - 调用参数：提示词、输出上限、温度、超时秒数、并发上限。后两项留空时占位符显示当前全局值。
  - 高级（默认折叠）：附加请求头、附加请求体。
- 底部固定：实际调用地址、外部服务提醒、测试连接结果区、「测试连接」「保存」「取消」。
- Esc 和点遮罩关闭（有未保存改动时先确认）。焦点进入抽屉、关闭后回到触发按钮。

保留 `web/tests/e2e-models.cjs` 用到的 `data-testid`（`model-add`、`model-preset`、`model-field-*`、`model-test`、`model-result`、`model-save`、`model-form`、`model-edit-<id>`、`model-delete-<id>`、`model-activate-<id>`、`model-card-<id>`、`model-endpoint`、`model-external-warning`、`classify-model`），结构变了就同步改 e2e 断言，不要删断言了事。`model-activate-<id>` 若因下拉取代而不存在，e2e 改为操作「识别用」下拉。

改了 JS/CSS 就更新 `web/index.html` 里对应的 `?v=` 版本号。

### 3. 文档

- `docs/CONTRACT-v2.md` 追加「修订 22　模型配置页重做与每模型超时、并发」。
- `README.md`「接入模型」一段按新页面改写，配置表补一句：超时、并发可按模型覆盖。

## 完成定义

- `python -m unittest discover -s server/tests` 全部通过，新增测试覆盖：迁移到 schema 9；两字段校验边界；overlay 用模型超时；默认模型的两个隐藏设置；某模型满额时其他模型的页照常派发、该模型并发不超限（用桩上游计数）。
- `node web/tests/verify.cjs` 通过；`web/tests/management.test.cjs` 补新页面的单元测试（用途卡片切换、分类跟随、抽屉打开关闭与未保存确认、两新字段的提交与留空）。
- `node web/tests/e2e-prototype.cjs` 能跑就跑；沙箱里起不了浏览器就在 progress 里写明，由 Claude 在沙箱外跑。e2e 截图要有 1536x900、1366x768、390x844 三种尺寸的模型页和抽屉。
- 所有含中文的文件写完做 `???` 自检。

## 文件归属

可改：`server/model_profiles.py`、`server/db.py`（仅迁移）、`server/runtime_settings.py`、`server/queue_worker.py`、`server/classify.py`、`server/admin_api.py`、`server/categories.py`（仅删除保护需要时）、`server/tests/` 下相关测试、`web/management-models.js`、`web/management.css`、`web/index.html`（仅版本号）、`web/core.js`（仅模型相关常量）、`web/tests/management.test.cjs`、`web/tests/e2e-models.cjs`、`docs/CONTRACT-v2.md`、`README.md`。
禁碰：其他文件；`lib/`；`docs/figures/`；`qa/classify/samples`、`qa/locate/fixtures`；任何密钥文件。

## 边界

- 后端只用标准库、兼容 Python 3.8；前端无构建、classic script、Chrome/Edge 80+。
- 不连外网模型、不连非本机数据库。MySQL 测试由 Claude 跑，你在 progress 里注明需跑的命令。
- 不改运行参数页的其他行为，不改识别、分类的提示词与解析逻辑。

## 回话

每 3 步写 `qa/dispatch/T32-models-page.progress.md`。自定取舍记「裁决：决定；理由；错了代价」。完成后在结果文件里只回：结论、改动文件清单（文件:行号）、测试结果、未完成项。不贴源码。
