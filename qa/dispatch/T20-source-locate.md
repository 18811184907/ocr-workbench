# T20 解析结果定位原件（近似定位，预留精确框）

工作目录 `e:/大模型/OCR/ocr-app`。先读 AGENTS.md，遵守编码与架构约束。当前工作区有未提交的 T19 改动（结果区块卡片、图标工具栏），在其上继续，不要回退或重写它们。

## 目标

作业台「文档解析」视图里，点击某个结果区块，左侧原件滚动到对应位置并高亮这一段；反过来点击原件某处，右侧对应区块高亮并滚入视野。当前模型只返回文字、不返回坐标，所以先做近似定位：

1. **算原件的行带**：浏览器读取页图，按行统计墨迹（复用 `web/media.js` 里 `split()` 已有的灰度、背景估计、`rowInk` 计算逻辑，抽成共享函数，`split()` 改为调用它，行为不变）。定位用途可先把图缩到宽 ≤ 1000 px 再算，降低开销。结果按页图地址缓存，翻页或重新识别后失效。
2. **纯函数放 `web/core.js` 并导出**：
   - `inkBands(rowInk, height)`：把有墨迹的连续行合成行带 `{top, bottom, ink}`，小于约 0.4% 图高的空隙并入同一带，过滤掉零星噪点行。
   - `locateBlocks(blocks, bands, height)`：按顺序单调对齐。每块权重取其可见文字长度（去掉 Markdown 表格竖线、分隔行、`#` 等标记），每带权重取墨迹量；按累计比例把每块映射到连续的若干行带，边界吸附到带边缘。返回与 blocks 等长的数组 `{top, bottom}`（0–1 的图高比例，左右为整宽），`exact: false`。块数或带数为零时返回空数组。
   - `blockRegions(blocks, regions)`：精确接口。若页面数据带 `regions`（数组，元素 `{bbox: [x0, y0, x1, y1]}`，0–1 比例，按阅读顺序）且长度与 blocks 一致、坐标全部合法，返回 `{left, top, right, bottom, exact: true}` 数组；否则返回 null，调用方退回近似定位。当前后端不返回 regions，不改后端。
3. **界面（`web/workspace.js`、样式）**：
   - 页图外包一层相对定位容器，缩放宽度作用在容器上，高亮框用百分比定位叠在图上，缩放后位置仍正确。
   - 点击区块卡片空白处或按 Enter（不含复制、编辑按钮）：卡片标记选中，原件内出现高亮框并平滑滚动到框的上方留约 1/4 视口。近似框用虚线浅色底，精确框用实线；框旁小标签写「近似位置」或不写（精确）。
   - 点击原件图：按点击的纵向比例（精确框时按点所在框）找到区块，卡片选中并滚入右侧视野，同时画框。
   - 没有页图（示例样张、原件已清理、未上传、加载失败）、页无文本、编辑模式下不做定位，也不报错。行带计算失败时静默退回不定位，并在控制台以外不弹提示。
   - 切页、切模式、重新识别、文本被保存修改后，清除旧高亮。
   - 手机竖屏（单栏切换）下点区块时先切到原件栏再滚动，沿用现有切栏方式；若现有界面没有切栏入口，只做桌面双栏，手机上点击不报错即可，在结果里说明。
4. **契约**：在 `docs/CONTRACT-v2.md` 修订记录追加「2026-11-24 修订 14」，写清近似定位规则、精确接口的 regions 格式（预留，后端暂不返回）、高亮清除时机。AGENTS.md、README.md 中「修订 13」改为「修订 14」。
5. **缓存版本**：改过的 js/css 在 `web/index.html` 的 `?v=` 统一升到 `20261124a`。

## 完成定义

- `web/tests/` 新增 `source-locate.test.cjs`：覆盖 inkBands 合并空隙与去噪、locateBlocks 单调且覆盖全部带、表格标记不计权重、零块零带、blockRegions 合法与非法输入（越界、长度不符、非数字）。
- `web/tests/e2e-prototype.cjs` 增加一段：模拟模式导入一张多段文字图（可用 `e:/大模型/OCR/测试文件/` 中的 png，或脚本内生成），识别完成后点第二个区块，断言原件内高亮框可见、位于图内、顶部比例大于第一块的框；点击原件下部，断言靠后的区块被选中；切页或进入编辑后高亮消失。截图 `source-locate`。
- `python -m unittest discover -s server/tests`、`node web/tests/verify.cjs`、全部 `node web/tests/*.test.cjs` 通过。沙箱起不了浏览器时 e2e 交回由 Claude 运行，在结果里写明。

## 产出与回话

- 每 3 步写 `qa/dispatch/T20-source-locate.progress.md`；自定取舍记「裁决：决定；理由；错了代价」。
- 结果写到 `--out` 指定文件：结论、改动文件:行号、测试命令与结果、未验证项。不贴源码。

## 文件归属

可改：`web/core.js`、`web/media.js`、`web/workspace.js`、`web/workspace.css`、`web/responsive.css`、`web/index.html`、`web/tests/source-locate.test.cjs`（新）、`web/tests/e2e-prototype.cjs`、`web/tests/verify.cjs`（仅当需要补断言）、`docs/CONTRACT-v2.md`、`AGENTS.md`、`README.md`。

禁碰：`server/` 全部、`web/vendor/`、`web/app.js`、`config.json`、`.claude/`、`dist/`、测试文件目录里的原有文件。

## 边界

- 不引入新的第三方库，不加外网资源，classic script，兼容 Chrome/Edge 80+。
- 识别文本一律 textContent 或经 DOMPurify，不新增 innerHTML 拼接。
- 不提交、不推送。
