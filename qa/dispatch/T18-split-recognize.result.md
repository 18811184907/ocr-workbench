# T18 交回结果

核心实现和指定的 SQLite、前端完整测试已通过，但 T18 尚未达到完整可用状态：HTTP 层仍把分段 JSON 限制为 64 KB。派发仅允许修改 `server/app.py` 的路由白名单；本次未获得扩容回复，因此未修改该文件。必要的两行补丁及独立回归用例已备好，交 Claude 应用并验证。浏览器及 MySQL 验证也待 Claude 完成。

## 目标结论与位置

| 目标 | 结论与文件位置 |
|---|---|
| 分段接口 | `server/api.py:34` 加入路由白名单，`:105` 在事务外分派同步识别，`:137` 实现图片校验、权限、版本、状态、同页互斥、结果写入和失败恢复；`:174` 写 `recognize_split`，detail 仅为 strips、status。HTTP 大请求限制尚待下述补丁解除。 |
| 共享模型并发 | `server/queue_worker.py:109` 使用标准库线程同时提交有序切片，每段复用整页 slots 和同一配置快照；继续调用既有 recognize、tidy；汇总 length、near_limit、done、empty。 |
| 文本拼接 | `server/tidy.py:73` 新增纯函数 `join_strips`，实现普通拼接、相同表头去重、不同表头保留为数据、无表头续接、不同列独立保留，最终整体 tidy。 |
| 前端切点与裁图 | `web/core.js:218` 实现受最小段高约束的切点算法；`web/media.js:206` 使用同源原图、亮度中位数、60 亮度差计数、canvas 裁图及既有 encode 压缩。 |
| 自动触发与手动入口 | `web/workspace.js:66` 管理会话记录和队列，`:82` 检查自动触发，`:94` 每次只处理一页；`:35` 新增按钮，`:425` 按权限及状态控制显示；`:90` 显示“分段重识别中”。length 自动三段，near_limit 自动两段，手动每次两段，可重复。 |
| 文档 | `docs/CONTRACT-v2.md:57` 补审计动作，`:237` 追加修订 12，包括新增模型默认提示词约定；`AGENTS.md:14`、`README.md:97` 仅调整本次所需版本引用。未修改模型配置文件。 |
| 脚本资源 | `web/index.html:273`、`:275`、`:284` 更新改动脚本缓存参数；复用已有 media.js，无新增生产脚本或第三方依赖。 |
| 后端测试 | `server/tests/test_split.py:16` 起检查四类拼接；`:58` 起检查 2/3/4 段、版本、状态、图片、权限、恢复、人工文本、审计、共享槽、核对状态和配置快照。 |
| 前端测试 | `web/tests/split.test.cjs:4` 检查切点；`web/tests/media-split.test.cjs:30` 检查像素统计及裁图；`web/tests/workspace.test.cjs:106` 起检查自动队列、防重复、失败、手动重复及轮询。 |
| 浏览器用例 | `web/tests/e2e-prototype.cjs:98` 起等待 long 页自动达到 done/split，断言页面显示“识别完成”，刷新后仍保留 split。用例尚未在浏览器中完成执行。 |

## 裁决

- 裁决：保留三参数 `splitPoints`，通过 `rowInk.width` 提供行宽；理由：行墨迹像素数不能独立换算为行宽 0.5%，已提前询问，未收到其他选择；错了代价：后续调用方需遵守该属性约定。约定已写入修订 12。
- 裁决：HTTP 扩容交为独立补丁，未直接修改 app.py；理由：用户对该文件的授权仅限路由白名单；错了代价：超过 64 KB 的合法分段请求当前返回 413，当前实现不适合直接交付真实大图使用。
- 裁决：模拟分段调用把文件名中的 long 标记换为 strip，真实调用仍用原名；理由：模拟器按文件名决定整页截断，切片应能正常结束，且模型客户端不可改；错了代价：模拟识别文本里会显示替换后的文件名。
- 裁决：失败恢复只还原本次领取改变的状态和时间，不回写旧文本；理由：识别期间其他会话可能保存人工修改，领取时未改原文本；错了代价：外部取消或重试按既有状态规则优先，旧任务不覆盖后续任务。
- 裁决：审计 recognize_split 仅在成功写入结果时记录；理由：与整页结果审计及本接口结果状态对应；错了代价：失败尝试不新增该动作的审计行。
- 裁决：沿用项目已有 canvas、标准库线程、图片校验和 CDP 页面对象，不引新开源依赖；理由：已有模块满足功能和部署限制；错了代价：浏览器运行仍受当前 CDP 环境影响。

## 实测结果

| 命令或检查 | 结果 |
|---|---|
| `python -m unittest discover -s server/tests` | 退出 0，237 项，12 项跳过，204.193 秒；SQLite。 |
| `node web/tests/verify.cjs` | 退出 0，69 项全部通过；包含语法、资源、行长、DOM 标识、无不安全 HTML 写入、无外网资源及中文完整性检查。 |
| `node web/tests/e2e-prototype.cjs` | 退出 1，CDP timeout: Page.enable；未进入页面断言，不计为通过。 |
| `python qa/dispatch/T18-http-limit.test.py` | 退出 1，约 70 KB 的合法请求得到 413，预期 200，确认 HTTP 上限缺口。 |
| `git apply --check qa/dispatch/T18-http-limit.patch` | 退出 0，补丁可应用；未实际应用。 |
| portable 完整验证入口 | 返回未通过：缺少 `.codex/portable-checks.json`。本次文件归属未包含该目录，未写配置。不能称为 portable 验证通过。 |
| Python 3.8、类型、构建 | 后端完整测试内的 AST 检查通过；后端标准库、前端无构建步骤，项目未设单独类型检查。未用真实 Python 3.8 运行时执行。 |
| 中文检查 | 本进度、结果及新增修订 12 内容执行 formal 检查，error 清零；提示中的“须”为接口规则，“覆盖”为人工文本保护，保留其技术含义。原文件全量检查仍报告既有技术用词，未扩大修改范围。 |
| UTF-8 与差异 | 改动内容为 UTF-8；前端完整检查通过，`git diff --check` 退出 0。AGENTS 的原有自检示例含三个问号字面量，不能对该规则文件自身用简单包含判断认定中文损坏。 |

测试先观察失败再实现：接口及拼接首轮 6 项失败、4 项缺函数错误；切点首轮 3 项失败；自动触发首轮 2 项失败。canvas 测试将亮度差阈值受控改为 200 后实际失败，恢复为 60 后通过。新增人工重复及轮询测试先发现测试替身不模拟 DOM 布尔转换、服务端与客户端引用隔离，修正替身后通过，未改变生产逻辑来适应替身。

## Claude 待执行

1. 应用传输层补丁：`git apply qa/dispatch/T18-http-limit.patch`，随后执行 `python qa/dispatch/T18-http-limit.test.py`，确认合法大请求从 413 变为 200。补丁只为 split 增加四张最大图片 Base64 体积及 JSON 余量的上限，不改变 region 和普通 JSON 的限制。
2. 补丁应用后重跑 `python -m unittest discover -s server/tests`、`node web/tests/verify.cjs`。
3. 在隔离环境外运行 `node web/tests/e2e-prototype.cjs`，核实自动切片、按钮位置与处理中提示。当前环境仅完成了 Node 测试替身下的 canvas 验证。
4. 使用 Claude 已提供的本机测试库，在设好 `OCR_TEST_DB=mysql`、`OCR_TEST_MYSQL_*` 后运行 `python -m unittest discover -s server/tests`；同时运行 `python qa/dispatch/T18-http-limit.test.py`。本次未连接 MySQL 或任何非本机数据库，未猜测连接信息。
5. 在具有目录写权限的执行环境配置 `.codex/portable-checks.json`，使 test 参数顺序执行完整后端和前端检查，再运行 `python C:/Users/Hebb/.codex/portable-tools/checks.py verify --project .`。需要浏览器验证的验收项单独保留结果。

未验证：真实模型的识别效果、耗时与限流；MySQL；实际 Python 3.8 运行；浏览器像素解码及最终版面；HTTP 补丁应用后的大请求。未调用真实模型，未改数据库结构及禁改文件，未切分支、未提交。接手时已有的工作区改动均保留。
