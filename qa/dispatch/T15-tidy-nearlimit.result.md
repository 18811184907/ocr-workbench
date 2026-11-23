# T15 交接结果

T15 代码与说明已完成，SQLite 全量测试及前端验证通过。当前分支为 `feat/prototype-system`，未切分支或提交。

## 目标结论与位置

1. 接近上限判截断：`server/queue_worker.py:15` 定义阈值常量 0.85；`server/queue_worker.py:229` 接收 usage，非模拟、非空且未以 length 结束的结果，数值计数达到本次配置 max_tokens 的 85% 时记 truncated / near_limit。length 保留原判定；局部识别原路径无截断判断，维持原有范围。`server/tests/test_tidy_worker.py:28` 验证 90%、85%、低于阈值、50%、None 和无效计数；`:40` 验证 length。
2. 格式修正：新增 `server/tidy.py:55` 的 tidy；`server/tidy.py:15` 修复表格游离行；`server/queue_worker.py:125` 在整页和局部识别共用返回路径调用一次，模拟模式跳过。沿用 `server/queue_worker.py:262` 起的写入逻辑，修正后文本保存到 model_text，未人工修改时同步到 text。`server/tests/test_tidy.py:18` 起验证规则正反例，`:60` 验证真实报销单，`:71` 验证内容字符子序列及仅删除引导语和外层标记。`server/tests/test_tidy_worker.py:44` 起验证写入、人工编辑保留、empty、模拟和局部识别。
3. 接口约定：`docs/CONTRACT-v2.md:227` 追加 2026-11-22 修订 11，说明 near_limit、阈值、格式规则与只改格式原则。`AGENTS.md:14`、`README.md:97` 仅将修订 10 更新为修订 11。
4. 测试先行：新增 17 项定向测试，恒等占位实现和原队列逻辑实际产生 29 个失败断言；实现后同组通过，再执行完整验证。未调用真实模型，未修改 ocr_client.py、数据层、配置或前端文件。

## 裁决

- 裁决：模拟模式跳过格式修正及新增阈值判断；理由：派发要求模拟行为不变；错了代价：模拟数据不展示新修正效果。
- 裁决：修正后为空的非模拟结果优先记 empty；理由：派发明确空结果仍判 empty；错了代价：空响应即使达到 token 阈值也不显示截断状态。
- 裁决：无效计数不触发 near_limit；理由：附加统计字段类型错误不应让成功识别失败；错了代价：异常类型的计数无法用于截断提示。
- 裁决：代码块内部不拼接表格，正文中间及未闭合代码块不解包；理由：只改格式并保留中间代码块；错了代价：这些代码块中的游离行保持原样。
- 裁决：不新增 .codex 配置或运行会写 web 目录的浏览器脚本；理由：遵守本次文件归属；错了代价：统一入口及浏览器验证仍需 Claude 补齐。

## 验证结果

| 检查 | 实际结果 |
|---|---|
| `python -m unittest discover -s server/tests -p test_tidy*.py` | 17 项通过，退出码 0 |
| `python -m unittest discover -s server/tests` | SQLite 224 项，跳过 12 项，213.857 秒，退出码 0 |
| `node web/tests/verify.cjs` | 60 项通过，附加静态检查通过，退出码 0 |
| Python 3.8 语法 | 四个新增或修改的 Python 文件使用 ast 的 3.8 语法解析通过；未引入第三方依赖或 3.9+ 语法和标准库新函数 |
| UTF-8 与差异 | 修改文件读取通过；AGENTS.md 与原版相比只有修订数字变化，其原有编码检查命令含三个问号，已按原版核对；`git diff --check` 通过 |
| 中文说明 | 新增修订说明及进度、结果文件执行 formal 检查，error 0；历史说明中的提示保留，不超范围改写；规则中的“如下”和 Markdown 表格对齐术语保留 |
| 安全与范围 | 只处理文本和结果状态，无新增网络调用、配置变更或数据表结构变化；人工编辑文本保留 |

## 未验证项

- MySQL：按派发由 Claude 使用本机测试库执行同一完整后端命令；本次未尝试连接，未将其写为连接失败。
- 浏览器：未执行 `node web/tests/e2e-prototype.cjs`。该脚本固定写入 `web/tests/screenshots/`，超出本次文件归属，由 Claude 补验。
- Python 3.8 实际运行环境：当前解释器为 Python 3.12.7；已检查 3.8 语法与所用标准库，但未在便携版 3.8 解释器运行测试。
- 统一入口：已执行 `python C:/Users/Hebb/.codex/portable-tools/checks.py verify`，提示缺少 `.codex/portable-checks.json`，未通过；该路径不在本次可改范围。上述后端与前端命令均实际完整运行，不以局部结果代替。
- 构建和独立类型检查：项目无前端构建步骤，本次未发现单独类型检查配置；已执行项目规定的 Python 测试及前端语法检查。

并行工作产生的 `.gitignore`、`qa/bench/`、T16 文件未触碰；既有计划与派发文件保留。
