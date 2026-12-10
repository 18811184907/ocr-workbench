# T22 定位改为「模型返回坐标才显示」，自适应

工作目录 `e:/大模型/OCR/ocr-app`。先读 AGENTS.md。工作区有未提交的 T19、T20、T21 改动，在其上继续，不回退。

## 背景与使用者决定

使用者实测后认为，靠图像估算的近似定位（T20/T21）在真实公文上仍会对错位置。决定：**不返回坐标的模型不显示定位**；模型输出里带坐标时才显示精确框，系统按每页结果自动判断，管理员不需要开关。

目前已知带坐标输出的格式是 DeepSeek-OCR 的 grounding 格式（提示词 `<|grounding|>Convert the document to markdown.`）：

```
<|ref|>title<|/ref|><|det|>[[x1, y1, x2, y2]]<|/det|>
# 标题文字

<|ref|>text<|/ref|><|det|>[[x1, y1, x2, y2], [x1, y1, x2, y2]]<|/det|>
正文……
```

坐标按图宽高归一化到 0–999（官方代码除以 999）。标签常见 title、text、table、image、figure_caption 等。一个标签后可有多个框（取外接框），标签与内容之间、段与段之间的换行数不固定。

## 目标

1. **后端解析**：新增 `server/grounding.py`（标准库，Py3.8）。`render(raw) -> (text, regions)`：
   - 无 grounding 标签时返回 `(raw, None)`，原有流程不变。
   - 有标签时按段切分，去掉标签，每段内容单独过一遍 `tidy`，段间用一个空行拼接成最终 text；每段记 `{"bbox": [x0, y0, x1, y1], "start": s, "end": e}`，bbox 为 0–1 比例（÷999 后裁剪到 [0,1]），start/end 为该段在最终 text 中的字符偏移。内容为空的段（如 image 图块）不进 text，也不进 regions。坐标非法（非数字、不足 4 个、x0≥x1 或 y0≥y1）的段保留文字、不出 region。
2. **入库**：pages 表新增可空列 `regions`（TEXT，存 JSON）。SQLite 与 MySQL 都要迁移，按 `server/db.py` 现有 schema_version 迁移写法，两种后端共用接口。识别成功时 worker 用 render 的结果写 model_text、text、regions；分段重新识别（split）、失败、清空时 regions 置 NULL；重新识别覆盖。mock 模式同样走 render。
3. **接口**：PageDetail 增加 `regions` 字段。只在 `text == model_text`（未被人工改过）且 regions 非空时返回数组，否则返回 null。人工编辑后自然消失，「恢复本页」后自然恢复，不需要额外处理。
4. **模拟约定**：mock 模式下文件名含小写 `ground` 时，返回 grounding 格式的样例（一个标题、一段正文、一张两行表格、一个空内容的 image 段），坐标与 mock 页图大致对应即可。原有 `fail`、`blank`、`long`、`table` 规则不变，`fail` 优先。
5. **前端（`web/workspace.js`、`web/core.js`）**：
   - `blockRegions(blocks, regions)` 改为按字符偏移匹配：每个区块取起始偏移落在其中的 region（没有落入的取重叠最多的）；匹配不到的区块不可定位，其他区块照常。regions 为空、非数组或坐标非法时返回 null。
   - `pageRegions` 只用 `blockRegions`，删除对 `OCRMedia.imageInk`、`locateLayout`、`locateBlocks` 的调用与 inkCache。没有 regions 时：区块卡片和原件不响应定位点击，卡片不显示可点击的手势，不出任何框和「近似位置」字样。
   - 有 regions 时：卡片可点击并显示指针手势，原件上画实线框（沿用 `.source-highlight.exact` 样式），点原件按点所在的框选块；其余交互（滚动、缩放、手机切栏、切页清除）保持 T20 行为。
   - `web/media.js` 的 imageInk 去掉 mask 生成（split 用的 rowInk 保持不变）；如 imageInk 已无调用方则删除。
   - `web/core.js` 的 `inkBands`、`locateBlocks`、`locateLayout` 及 `qa/locate/` 工具保留不删（日后做「漏识别提示」可能复用），不在界面调用；在 core.js 对应位置写一行注释说明当前未接入界面的原因。
6. **模型预设**：`MODEL_PRESETS` 增加一项「硅基流动 DeepSeek-OCR（带坐标）」：openai 协议，`https://api.siliconflow.cn/v1`，模型 `deepseek-ai/DeepSeek-OCR`，提示词 `<|grounding|>Convert the document to markdown.`，说明写「返回每块坐标，可点击解析定位原文」。后端若有对应的预设或默认提示词表，同步。
7. **契约**：`docs/CONTRACT-v2.md` 追加「2026-11-24 修订 15」：近似定位停用；grounding 解析规则；pages.regions 列与 PageDetail.regions 的格式和返回条件；mock 约定；修订 14 中被取代的条目注明「由修订 15 取代」。AGENTS.md、README.md 的「修订 14」改为「修订 15」。改过的脚本 `?v=` 升到 `20261124d`。

## 完成定义

- `server/tests/test_grounding.py`：render 无标签原样返回；多段与多框外接；空 image 段跳过；非法坐标只丢 region；偏移 `text[start:end]` 与段内容一致；tidy 按段生效。
- 后端集成测试：mock `ground` 文件识别后 PageDetail.regions 为数组；人工 PUT text 后为 null；恢复本页后恢复；split 后为 null。
- 迁移测试：旧库（无 regions 列）升级后可读写。SQLite 跑 `python -m unittest discover -s server/tests`；MySQL 同一命令设 `OCR_TEST_DB=mysql` 与 `OCR_TEST_MYSQL_*` 再跑（沙箱连不上时在结果里写明，交 Claude 运行）。
- 前端单测更新 `web/tests/source-locate.test.cjs`：偏移匹配、部分区块无 region、非法输入返回 null；删去已不在界面使用的断言只限于界面相关部分，core 算法的单测保留。
- `web/tests/e2e-prototype.cjs` 的 sourceLocateFlow 改为：导入文件名含 `ground` 的图，点区块出现实线框且无「近似位置」；导入普通图，点区块不出框。`node web/tests/verify.cjs` 与全部 `*.test.cjs` 通过；浏览器起不来时交 Claude 运行。

## 产出与回话

- 每 3 步写 `qa/dispatch/T22-grounding-regions.progress.md`；取舍记「裁决：决定；理由；错了代价」。
- 结果写到 `--out` 指定文件：结论、改动文件:行号、测试命令与结果、未验证项。不贴源码。

## 文件归属

可改：`server/grounding.py`（新）、`server/queue_worker.py`、`server/api.py`、`server/db.py`（仅迁移）、`server/ocr_client.py`（仅 mock 分支）、`server/model_profiles.py`（仅预设或提示词表）、`server/tests/` 下新增或相关测试、`web/core.js`、`web/workspace.js`、`web/media.js`、`web/workspace.css`、`web/index.html`、`web/tests/source-locate.test.cjs`、`web/tests/e2e-prototype.cjs`、`docs/CONTRACT-v2.md`、`AGENTS.md`、`README.md`。

禁碰：`server/_vendor/`、`web/vendor/`、`web/app.js`、`qa/locate/`、`config.json`、`.claude/`、`dist/`。

## 边界

- 后端只用标准库；不连真实模型和外部服务；不提交、不推送。
- 识别文本一律 textContent 或经 DOMPurify。
