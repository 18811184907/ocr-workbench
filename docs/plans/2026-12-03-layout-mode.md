# 复杂版面模式（版面分析）实施计划

日期：2026-12-03　对应契约修订 23（待写）　schema 9 → 10

## 目标

识别分两种模式：

- **常规模式**（现状）：整页图片直接发给识别模型。
- **复杂版面模式**：整页图片发给 PaddleOCR-VL 产线服务的 `/layout-parsing`。服务先用 PP-DocLayoutV3 切出标题、段落、表格、公式等区块并排好阅读顺序，再逐块识别，最后返回整页 Markdown 和每块坐标。

使用者已拍板（2026-12-03）：

1. 模式按材料类别设默认值，上传时可以改。
2. 产线服务由使用者方运维部署在模型服务器上，我方提供部署说明（`docs/deploy-layout-service.md`），应用侧先对本机桩服务开发和测试。

## 不做的事

- 不在本程序后端引入 PaddlePaddle 或 PaddleX。版面分析只在模型服务器上运行，本程序只发 HTTP 请求。
- 不做自动判断复杂度。
- 不用产线的多页合并接口 `/restructure-pages`，仍逐页识别、逐页保存。

## 接口与数据

### 1. 模型库：新增协议 `paddlex_layout`

- `model_profiles.protocol` 增加取值 `paddlex_layout`，界面名称「PaddleOCR 版面分析服务」。
- `base_url` 填服务根地址（如 `http://10.0.0.12:8080`），实际调用地址为 `base_url + /layout-parsing`。`model` 字段可填任意说明文字（如 `PaddleOCR-VL-1.6`），不参与请求。
- 密钥可为空。有值时以 `Authorization: Bearer` 发送（兼容运维在前面加网关）。
- 超时、并发上限沿用修订 22 的按模型参数。提示词、输出上限、温度在此协议下隐藏，不发送。
- 「测试连接」用内置的一张小图请求一次，显示区块数和前 200 字。
- 服务商预设增加一项「PaddleOCR 版面分析（本地部署）」。

### 2. 设置：复杂版面用哪个服务

- 新运行参数 `layout_model_id`：-1 表示未启用（默认），正数为模型库中 `paddlex_layout` 协议模型的 id。经 `PUT /api/admin/settings` 保存，可用环境变量 `OCR_LAYOUT_MODEL_ID` 锁定。
- 模型配置页的上方由两张卡片改为三张：分类模型、识别模型、版面分析模型（使用者 2026-12-03 定名定序）。第三张的下拉只列 `paddlex_layout` 协议模型，加一项「不启用」。
- `GET /api/admin/models` 增加 `layout_model_id`、`layout_locked`；每项增加布尔 `layout`。删除正用于复杂版面的模型返回 409 `MODEL_IN_USE`。
- 未启用时，所有复杂版面开关在界面上置灰，并提示「管理员尚未配置版面分析服务」；后端按常规模式处理。

### 3. 材料类别：默认模式

- `categories` 增加 `layout_mode INTEGER NOT NULL DEFAULT 0`。
- 材料类别页每个类别加开关「复杂版面（先做版面分析）」。「通用」「未分类」也可以设。
- 类别默认是选模式的主要途径：复杂类别（表格多、多栏、带公式或印章栏的申请书、报表等）由管理员设为默认「版面分析 + 识别」，该类材料无需经办人操作即走复杂版面；上传复选框只用于个别材料例外。
- 初始默认值：新建类别默认关闭。升级时不改已有类别，由管理员逐个开启；演示库建议开启「对公开户」（多表格申请书），「身份证件」保持关闭。
- 材料类别列表显示「复杂版面」标签，管理员一眼看出哪些类别会走版面分析。
- `GET /api/categories`（经办人可见）返回每项 `layout_mode`，供上传界面预填。

### 4. 材料：本次用哪种模式

- `documents` 增加 `layout_mode INTEGER NULL`，以及 `layout_source`（`category` 或 `user`）。
- `POST /api/documents` 接受可选 `layout`（true/false）。省略时取所选类别的默认值，`layout_source='category'`；传了则 `layout_source='user'`。
- 智能识别的材料在分类完成、路由到类别时：`layout_source` 不是 `user` 的，按新类别的默认值重新确定。
- 上传界面在类别选择旁加复选框「复杂版面」，选类别时自动勾选或取消勾选，用户可以再改。智能识别时复选框显示「按分类结果」，用户手动勾选后固定为用户设定。
- 详情和摘要返回 `layout_mode`。工作台页头显示小标签「复杂版面」。
- 对外接口 `POST /api/v1/jobs` 接受同名可选参数 `layout`（JSON 字段，或 PDF 提交时放在查询串）。

### 5. 识别队列

- 页所属材料 `layout_mode=1` 且 `layout_model_id` 有效时，走版面分析调用；否则走常规调用（现有逻辑不变）。
- 请求体（JSON）：

  ```json
  {"file": "<页图 base64>", "fileType": 1,
   "useDocOrientationClassify": false, "useDocUnwarping": false,
   "useLayoutDetection": true, "prettifyMarkdown": true,
   "returnMarkdownImages": false, "visualize": false}
  ```

  关闭方向矫正和去弯曲，保证返回坐标与原页图像素一致。
- 返回 `errorCode != 0`、HTTP 非 200、超时：按现有上游错误码处理（`UPSTREAM_ERROR` / `UPSTREAM_TIMEOUT`），沿用重试次数。
- 结果：
  - 文字取 `result.layoutParsingResults[0].markdown.text`，再经现有 tidy 格式修正。
  - 坐标取 `prunedResult.parsing_res_list`，按 `block_order` 排序，每项 `block_bbox` 除以 `prunedResult.width/height` 归一化到 0–1。按区块内容在最终文字中依次查找，得到 `start/end` 偏移，写入 `pages.regions`（格式同修订 15）。找不到的区块只丢坐标，文字照留。
  - 字段名以实测为准：官方文档未写明 HTTP 返回中 `prunedResult` 的内部字段，部署后用真实服务抓一份返回存入 `server/tests/fixtures/layout-parsing.json`，测试以此为准。
- 并发：版面分析服务作为一个模型计数，沿用修订 22 的 `ModelSlots`。
- 失败回退：新运行参数 `layout_fallback`（默认开）。版面分析调用最终失败时，本页改用常规模式重试一次，页上记警告「版面分析失败，已按常规识别」。关闭则本页直接失败。
- 模拟模式：返回固定 Markdown 和两块坐标，供 e2e 使用。

### 6. 存储升级

- schema 10：`categories.layout_mode`；`documents.layout_mode`、`documents.layout_source`。SQLite 与 MySQL 两条路径都写迁移，旧材料为 NULL，按常规模式处理。

### 7. 审计与统计

- `page_recognized` 审计详情加 `layout:true`。
- 运行状态页的模型卡片增加「复杂版面」行：服务地址、今日调用页数、平均耗时、失败数。

## 任务拆分

| 编号 | 内容 | 主要文件 |
|---|---|---|
| L1 | schema 10、迁移、类别和材料字段、`layout_model_id` 等设置项 | server/db.py, runtime_settings.py, categories.py, documents.py |
| L2 | `paddlex_layout` 协议：校验、测试连接、请求与结果解析、regions 生成、模拟回复 | server/model_profiles.py, 新 server/layout_client.py |
| L3 | 队列分流、回退、并发计数、审计、统计 | server/queue_worker.py, admin_api.py |
| L4 | 管理端：第三张用途卡片、协议表单、材料类别开关 | web/management-models.js, management-admin.js, management.css |
| L5 | 上传与工作台：复选框、标签、对外接口参数 | web/upload.js, workspace.js, server/api_v1.py, docs/API-v1.md |
| L6 | 测试：本机桩 `/layout-parsing` 服务、后端单测（两种数据库）、前端单测、e2e 截图 | server/tests/, web/tests/ |
| L7 | 契约修订 23、README、部署说明 | docs/ |

L1→L2→L3 有先后依赖；L4、L5 可在 L1 完成后并行。

## 验收

- 后端：`python -m unittest discover -s server/tests`，SQLite 与 MySQL 各一遍。
- 前端：`node web/tests/verify.cjs`；`node web/tests/e2e-prototype.cjs` 新增复杂版面流程，截图核对管理页三张卡片、上传复选框、工作台标签和精确定位框。
- 真实服务（运维部署后）：用 `qa/bench` 挑 5 页含表格、双栏、公式的真实页，对比两种模式的漏字率、表格还原和耗时，报告写入 `qa/bench/layout-report.md`。

## 风险

- **返回字段未写进官方 HTTP 文档**：已安排部署后抓真实返回作测试样本，解析代码只依赖样本里实际存在的字段。
- **速度**：逐块识别比整页慢，单页可能多数秒。复杂版面只对选中的类别或材料开启，常规材料不受影响。
- **服务挂掉**：默认回退常规识别，识别不中断。

## 实施记录（2026-12-03）

与上文计划的差异：

- 材料只在用户显式设定时存 `layout_mode`；跟随类别时存空值，识别时按当时的类别判断。这样智能识别分类后、改类别后都自动跟随，不用改分类流程。
- 「通用」「未分类」不是类别表中的行，不能单独设默认值，视为不开启；经办人可在上传时勾选。
- 工作台不另加「复杂版面」标签，页面的模型标签已显示「版面分析 · 服务名」或回退说明。
- 运行状态页的复杂版面统计、审计详情 `layout:true` 本期未做，留待接上真实服务后按需要补。
- 返回字段已用真实服务核对（同日，虚构样页，返回存为 `server/tests/fixtures/layout-parsing.json`）：字段名与文档一致；表格的 `block_order` 为 None，故改为保持列表原顺序；双栏正文并入同组首块、右栏块内容为空，故把空块的框并入首块。单页约 2 秒。
