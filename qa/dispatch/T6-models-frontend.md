# 派发 T6：前端实现「模型配置」（契约修订 9）

仓库 `e:\大模型\OCR\ocr-app`，分支 `feat/prototype-system`，不要切分支、不要提交。先读 `AGENTS.md`、`docs/CONTRACT-v2.md` 修订 7、8、**9**、`qa/dispatch/T2-frontend.md` 与 `T2-frontend-R1.md`（格式与实现约束全部仍有效：classic script、Chrome/Edge 80+、textContent、单行 ≤160 字符、单文件约 800 行内）。后端由另一个执行者同时按修订 9 开发，你按契约写，不要改后端。

## 目标

1. **设置页新增第一个页签「模型配置」**（建议新文件 `web/management-models.js`，`index.html` 引用）：
   - 列表：每个模型一张卡片或一行，显示名称、协议（OpenAI 兼容 / Anthropic）、调用地址 `endpoint`、模型名、密钥「已配置 / 未配置」、「当前使用」标记、`external` 时显示「外部服务」标记。操作：编辑、测试连接、设为当前使用、删除（id=0 无删除；当前使用中的删除按钮禁用并提示）。
   - 新增 / 编辑表单（novalidate，错误显示在表单内，后端 400 按 `error.details.field` 标出该项）：服务商预设下拉（只在新增时出现，选中后填表）、名称、协议、接口地址、模型名称、密钥（password 输入，可切换显示；编辑时留空表示不改，另有「清除密钥」）、提示词（多行）。「高级」折叠区：输出上限、温度（可留空表示不发送）、附加请求头（JSON 文本框，编辑时显示已有头名、留空表示不改）、附加请求体（JSON 文本框）。表单下方实时显示「实际调用地址」（core.js 里实现与契约一致的解析函数，id=0 原样显示）。地址为外部时表单内显示提示「材料图片会发送到该外部服务」（前端判定规则与契约一致，放 core.js）。id=0 只显示可改的五项，被环境变量锁定的字段只读并注明。
   - 「测试连接」：表单里测试未保存的值（`POST /admin/models/test`，编辑时带 id）；结果区显示通过与耗时、识别样例文字，或失败的错误码、HTTP 状态、上游返回信息。测试中按钮禁用，429 提示「已有测试在进行，请稍候」。
   - 「设为当前使用」：外部地址先弹窗确认「当前模型地址为外部服务，材料图片会发送到 {host}。确定使用？」。
   - 删除用确认对话框。
   - 页签顶部说明一行：「模型须支持图片输入。识别并发、超时、重试在运行参数中设置。」模拟模式（`/admin/settings` 的 mode 或 stats）时再加一行：「当前为模拟模式，识别不调用模型；测试连接会真实请求所填地址。」
2. **服务商预设**放 `core.js`（导出常量，单元测试覆盖）。每项含 label、protocol、base_url、model、prompt、说明。预设：
   - 行内 PaddleOCR-VL（vLLM 部署）：openai，地址留空（提示填内网地址，如 http://10.x.x.x:8000/v1），模型 `PaddleOCR-VL-1.6`，提示词 `OCR:`。
   - 阿里云百炼（通义千问 VL）：`https://dashscope.aliyuncs.com/compatible-mode/v1`，`qwen-vl-ocr-latest`。
   - 智谱开放平台：`https://open.bigmodel.cn/api/paas/v4`，`glm-4v-flash`。
   - 硅基流动：`https://api.siliconflow.cn/v1`，`Qwen/Qwen2.5-VL-72B-Instruct`。
   - 火山方舟（豆包）：`https://ark.cn-beijing.volces.com/api/v3`，模型留空，说明「填推理接入点 ID」。
   - OpenAI：`https://api.openai.com/v1`，`gpt-4o-mini`。
   - Google Gemini（OpenAI 兼容）：`https://generativelanguage.googleapis.com/v1beta/openai`，`gemini-2.5-flash`。
   - Anthropic Claude：anthropic，`https://api.anthropic.com`，`claude-haiku-5-5`。
   - Ollama 本机：`http://127.0.0.1:11434/v1`，`qwen2.5vl:7b`，说明「无需密钥」。
   - 自定义 OpenAI 兼容接口：全部留空。
   - 除 PaddleOCR 外提示词用契约里的通用默认提示词。预设下方固定说明：「模型名称以服务商当前文档为准，可直接修改。」
3. **运行参数页签**不再显示 `api_url`、`api_key`、`model`、`prompt`、`max_tokens`（其余模型组项保留，组标题改为「识别调用」）。
4. **模型标识**：首页模型标识改用 `/auth/me` 的 `settings.model_label`（为空显示「未配置模型」）；导出 TXT 的「来源」和 JSON 的 `source` 用各页 `model_label` 去重拼接（都为空时写「模型识别结果」）；页信息处可显示本页 `model_label`（放在不显眼位置，如文本栏页脚）。示例材料仍显示原型样张的来源。去掉 `core.js`、`index.html` 里写死的 `PaddleOCR-VL-1.6`（预设除外）。
5. **运行状态页签**显示当前模型名称、协议、是否外部。

## 完成定义

- `node web/tests/verify.cjs` 通过；`core.test.cjs` 覆盖新增纯函数（endpoint 解析、外部判定、预设结构、表单校验、导出来源拼接）正反例；新增或扩展 `management.test.cjs` 覆盖表单提交体（编辑时留空密钥不发送 `api_key`、清除密钥发送空串、JSON 文本框解析错误在表单内提示）。
- 更新 `web/tests/e2e-prototype.cjs` 与 `web/tests/e2e-proto-server.py`：在 e2e 服务进程里起一个本机桩上游（OpenAI 兼容，`/v1/chat/completions` 返回固定文字「桩模型识别结果」，校验 Bearer 密钥，错误密钥返回 401 `{"error":{"message":"invalid api key"}}`）。走查断言：管理员进「模型配置」、用「自定义」新增指向桩的模型、错误密钥测试显示「invalid api key」、改正后测试通过且显示样例文字、设为当前使用、首页模型标识变成新模型、删除非当前模型、经办访问不到该页签；原有全部断言保留。增加「模型配置」列表与新增表单两张截图（1536×900 与 1366×768）。沙箱里起不了浏览器就不跑，回话说明。
- 后端修订 9 未完成前依赖新接口的走查项允许失败，但脚本要写好。

## 产出与回话

- 每 3 步写 `qa/dispatch/T6-models-frontend.progress.md`；取舍记「裁决：决定；理由；错了代价」。
- 回话只写：结论、改动与新增文件及职责一句话、走查覆盖项、未验证项、裁决、发现的契约问题。不贴源码。

## 文件归属

- 可改：`web/**`（`web/vendor/` 只读）、`qa/dispatch/T6-models-frontend.progress.md`。
- 禁碰：`server/**`、`docs/**`、`AGENTS.md`、`README.md`、`design/**`、`dist/**`、`config*.json`。

## 边界

- 不调用任何真实模型地址。不做 git 提交。
