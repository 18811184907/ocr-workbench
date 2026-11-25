# T21 原件定位改为二维版面切分（方案 C）

工作目录 `e:/大模型/OCR/ocr-app`。先读 AGENTS.md。工作区有未提交的 T19、T20 改动，在其上继续，不回退。

## 背景

T20 的近似定位（`web/core.js` 的 `inkBands`/`locateBlocks`）只把页面切成横条，框都是整页宽。图纸在左、表格在右这类并排版面完全分不开。现在要在浏览器端做二维版面切分，让框落到真实的文字块上。精确接口 `blockRegions`（页面带 regions 时）保持不变、优先使用。

## 验收工具（已就绪，先跑一遍看基线）

- `python qa/locate/check.py --fn locateBlocks --draw`：现有算法基线，命中 19/53（36%）。
- `python qa/locate/check.py --draw`：评估新函数 `OCRCore.locateLayout`，标注图输出到 `qa/locate/out/`（绿=标注，蓝=命中，红=未命中）。
- 样本在 `qa/locate/fixtures/`：9 页真实识别结果和人工标注框，`note` 字段说明了模型的异常（漏识别标题、阅读顺序与版面不一致、把列表整理成表）。这些是使用者的真实材料，已 gitignore，不得提交、不得复制到别处。
- 掩码规则见 check.py 文档串，必须与 `web/media.js` 的 rowInk 一致。

## 目标与完成定义

1. `web/core.js` 新增并导出 `locateLayout(blocks, ink)`，`ink = {rows, mask, width, height}`（mask 为 Uint8Array，1=墨迹，行优先；rows 同 T20 的 rowInk，带 left/right）。返回与 blocks 等长的 `{left, top, right, bottom, exact:false}`（0–1 比例）；版面无法分析时返回 null，调用方退回 `locateBlocks`。
2. `python qa/locate/check.py` 达到：总命中 ≥ 85%；「必须命中但未命中」不超过 3 处；`10-1`、`12-1` 全部命中（单栏不退化）。最终数字写进结果。
3. `web/media.js` 的 `imageInk` 额外返回 mask（同一缩放图、同一阈值），`web/workspace.js` 的 `pageRegions` 改为 `blockRegions` → `locateLayout` → `locateBlocks` 依次回退；缓存仍按页图地址。高亮框按返回的 left/right 绘制，点击原件时按点到框的距离选块（点在框内优先）。
4. 单元测试 `web/tests/source-locate.test.cjs` 补充：用小尺寸合成掩码覆盖左右两栏切开、图形区（长线条、无规则行）被跳过、表格网格区识别、块数多于区域、全空掩码返回 null。`node web/tests/verify.cjs` 与全部 `*.test.cjs` 通过；`python -m unittest discover -s server/tests` 通过（后端不改，确认即可）。
5. 性能：1000×1415 的掩码上 `locateLayout` 单次 < 150 ms（在结果里写实测）。
6. `docs/CONTRACT-v2.md` 修订 14 的「近似定位」条目改写为新规则（切分、区域分类、匹配、回退），不新增修订号。`web/index.html` 中改过的脚本 `?v=` 升到 `20261124c`。

## 建议算法（可调整，用验收工具说话，取舍记裁决）

- **切分**：递归 XY-cut。先找横向全宽空白带切成条（阈值约 1 倍中位行高），条内再找纵向全高空白带切成栏（阈值取较大值，约 3 倍行高或 4% 宽度，避免把「报销人：李华    部门：…」这种行内空格切开），递归到不可再切为叶子。叶子带 bbox 和内部行带。
- **区域分类**：表格（多条接近区域全宽的横线 + 多条接近全高的竖线）、图形（有长线条但不成网格，或行高明显不规则、远大于中位行高）、文字（其余）。
- **匹配**：区块序列与叶子序列做单调动态规划。允许一个叶子容纳连续多块（叶内再用 T20 的行带比例 + 段首吸附细分），也允许一块跨连续多个叶子；文字叶子按「行宽 / 行高」估算可容纳字数，代价取 |ln((字数+3)/(容量+3))| 一类的比例差；跳过图形叶子代价很低，跳过文字叶子代价随容量增加（模型漏识别时可跳过）；table 块优先配表格叶子、其他块优先配文字叶子，类型不符加罚而不是禁止（9-6 中模型把列表输出成了表）。
- **栏的顺序**：模型的阅读顺序可能先右栏后左栏（9-x 页的尺寸表在左侧注释之前）。在纵向切分节点上尝试栏的排列（每个节点 ≤3 栏，总组合数上限约 24，超出用默认左到右），取 DP 代价最小的叶子顺序；代价相同取默认顺序。
- 输出框取所配叶子内实际墨迹的外接框；一块跨多个叶子时取外接框。

## 产出与回话

- 每 3 步写 `qa/dispatch/T21-layout-locate.progress.md`；取舍记「裁决：决定；理由；错了代价」。
- 结果写到 `--out` 指定的文件：check.py 最终输出全文（只有分数行，不含材料文字）、改动文件:行号、测试命令与结果、性能实测、未验证项。不贴源码。

## 文件归属

可改：`web/core.js`、`web/media.js`、`web/workspace.js`、`web/index.html`、`web/tests/source-locate.test.cjs`、`docs/CONTRACT-v2.md`、`qa/locate/check.py`（只能加功能，不得改命中判定、阈值和标注）。

禁碰：`qa/locate/fixtures/`（只读）、`server/`、`web/vendor/`、`web/app.js`、`config.json`、`.claude/`、`dist/`。

## 边界

- 不引入第三方库，classic script，Chrome/Edge 80+。
- 不为个别样本写特判（如按文件名、固定坐标）；规则须对一般文档成立。
- 不提交、不推送。
