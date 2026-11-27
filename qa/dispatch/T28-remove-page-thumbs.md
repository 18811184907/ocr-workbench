# T28 作业台：去掉原件左侧的页码条

工作目录 `e:/大模型/OCR/ocr-app`。先读 AGENTS.md。基线是提交 `242fadb`，工作区干净（未跟踪的 `docs/figures/` 别碰）。

## 背景

作业台原件预览左侧有一列页码按钮（`#page-thumbs`，每个按钮是页码 + 页状态小字，`web/workspace.js` 约 800-806、827-829 行）。原件已改为连续滚动，底部有页码输入框和上一页/下一页，这一列重复了；而且列太窄，「识别完成」被截断，「原件预览」标题也被挤压。使用者确认去掉。

## 要做的

1. 删除页码条：`web/index.html` 中的 `#page-thumbs` 元素、`workspace.js` 中生成与高亮它的代码、`workspace.css`/`responsive.css` 中 `.page-thumbs`、`.thumb` 相关规则（桌面与手机都删）。原件区域把这一列的宽度让出来。
2. 页状态不能丢：连续滚动里每页下方已有页脚「第 N 页」。页状态不是「识别完成」时，在页脚后面追加状态标签，例如「第 3 页 · 识别失败」「第 2 页 · 识别中」；颜色沿用现有状态色（失败/空白/截断用橙或红，识别中用主色，待识别/排队用灰）。识别完成不显示标签，保持干净。状态文字取自现有 `pageStatus(current, page)`（含分段重识别中）。状态变化时随现有刷新渲染更新，不新增轮询。
3. 跳页：保留底部页码输入框与上一页/下一页；确认删除后键盘、滚动联动、`switchPage` 的其他调用方都正常。
4. 检查 `#page-thumbs`、`.thumb` 在所有 js/css/测试里的引用都已清理；`verify.cjs` 的 DOM id 检查要能过。
5. 改过的 css/js 在 `web/index.html` 的 `?v=` 升到 `20261127c`。

## 完成定义

- `node web/tests/verify.cjs` 通过。
- `node web/tests/e2e-prototype.cjs`（含其调用的 mobile、models 等流程）与 `node web/tests/e2e-history.cjs` 通过。原来依赖 `.thumb` 的断言（`e2e-prototype.cjs` 约 118-120、139 行等）改为：通过页码输入框或上一页/下一页跳页后，当前页正确；页脚状态标签在非完成页出现、完成页不出现。
- 截图更新：`workspace-1536x900`、`workspace-1366x768`、`workspace-mobile-390` 等现有作业台截图。自己看：原件区域左侧没有空白窄列，「原件预览」标题完整。

## 产出与回话

- 每 3 步写 `qa/dispatch/T28-remove-page-thumbs.progress.md`；自定取舍记「裁决：决定；理由；错了代价」。
- 最后回复：结论、改动文件:行号、测试命令与结果、未验证项。不贴源码。

## 文件归属

可改：`web/index.html`、`web/workspace.js`、`web/workspace.css`、`web/responsive.css`、`web/core.js`（仅新增纯函数并带单测）、`web/tests/*.cjs`、截图。

禁碰：`server/`、`web/vendor/`、`web/management*`、`design/`、`config.json`、`.claude/`、`dist/`、`docs/figures/`。

## 边界

- 浏览器 e2e 若沙箱内起不了浏览器，写明交 Claude 运行。e2e 固定端口 8801/9251，不要动 8765 端口的演示服务器。
- 不引第三方库，classic script，Chrome/Edge 80+；后端不改。不提交、不推送。
- 所有文件 UTF-8 写入；通过脚本写 JS 时检查没有混入控制字符。
