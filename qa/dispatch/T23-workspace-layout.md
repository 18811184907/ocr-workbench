# T23 作业台布局：底部收回给工作区，原件连续滚动翻页

工作目录 `e:/大模型/OCR/ocr-app`。先读 AGENTS.md。工作区有未提交的 T19–T22 改动，在其上继续，不回退。

## 使用者要求

1. 作业台下方三条横栏（原件栏底部翻页行、文本栏底部「编辑本页/模型原文/恢复本页/字数/模型/已保存」行、整页底部「请逐页对照原件…/确认整份核对」行）都收回，让原件区和文本区向下延伸到页面底部。
2. 底部按钮改为浮动或移到上方。
3. 原件翻页支持鼠标滚轮直接连续滚动，参考百度 PaddleOCR 体验页：多页上下排成一列，滚动到哪页就是哪页。只借鉴交互，不照搬对方外观。

## 方案（已定）

- **整份操作上移**：`#confirm-review`、`#retry` 移到标题行右侧工具区，与「收藏」并排，主按钮样式不变。`#review-message` 放到标题下的 file-meta 行，作为一小段说明文字；原来的固定提示「请逐页对照原件，核实数字、遗漏及文字顺序」改为确认按钮的 title 提示。删除 `.review-bottom` 栏。
- **原件区浮动工具条**：`.page-controls` 改成悬浮在原件区底部居中的圆角工具条，带浅阴影，不占布局高度。内容依次为：上一页、可输入页码的输入框 / 总页数（回车跳页，越界取边界）、下一页、分隔线、缩小、百分比、放大、适合宽度。原件栏标题行的缩放按钮移到这里，标题行保留「原件预览」，并放 `#source-note` 与 `#retry-upload`。滚动时工具条保持可见，不挡住页图的关键区域（底部留出等高内边距）。
- **文本区底栏并入上方**：编辑本页、模型原文、恢复本页做成 `result-tools` 里的图标按钮（tabler 图标，用 title 和 aria-label 写中文名称；编辑态和原文态要有按下样式，原文本文字按钮的状态文案改用 title 和 aria-pressed 表达）。字数、模型名、保存状态并入 `.page-status-line`（第 N 页 · 状态 …… 字数 · 模型 · 已保存），保存失败时仍可点击重试。删除 `.text-foot`。新用到的 `ti-*` 图标须从 `web/vendor/tabler-icons` 的 CSS 里取码点，补到 `web/responsive.css` 的抽取规则中（verify.cjs 会检查）。
- **原件连续滚动**：`#original-stage` 内按页序纵向排列全部页图，每页一个 `.source-image-frame`（带页码 data 属性，页间留间距并显示小页码）。页图懒加载（`loading="lazy"`，进入视口附近才设 src）；未加载的页用前一张已知页图的宽高比占位，避免滚动条大幅跳动。滚动时用 IntersectionObserver 判定占视口最多的页为当前页，更新 `pageIndex`、页码输入框、缩略图选中态，右侧文本切换到该页；翻页按钮、缩略图点击、页码跳转则把对应页平滑滚动到顶部。示例样张、原件清理、未上传页在各自位置显示原有提示块，不中断列表。缩放作用于整列，缩放后保持当前页在视口内。
- **右侧文本**：仍只显示当前页（每页的编辑、保存、版本逻辑不变），切页时滚到顶部；正在编辑的页切走前沿用现有 flush 逻辑。
- **定位框（T22）**：高亮画在对应页的 frame 上；点区块时把该页滚动到框所在位置；点原件某页时，先切到那一页再按坐标选块。
- **手机（≤760px）**：工具条与按钮不能溢出屏幕；标题行按钮可换行；单栏切换沿用现有方式。
- 改过的 js/css 在 `web/index.html` 的 `?v=` 统一升到 `20261124e`。

## 完成定义

- 保留现有元素 id（`prev-page`、`next-page`、`page-label` 可改为输入框但需保留可读的页码文本或在结果中说明替代 id、`confirm-review`、`retry`、`edit-toggle`、`original-toggle`、`reset-text`、`char-count`、`save-hint` 等），改动后的 id 在结果中列出并同步改测试。
- `web/tests/e2e-prototype.cjs` 增加：多页 PDF 在原件区滚动到第 3 页时，页码显示 3、右侧显示第 3 页文本、缩略图第 3 页选中；页码输入框输入 2 回车后第 2 页滚到顶部；底部不再有 `.review-bottom`、`.text-foot`；原件区和文本区底边距离视口底部 ≤ 24px（1536×900 与 1366×768）；确认整份核对在标题行可点并完成原有流程。截图 `workspace-layout`（1536×900）、`workspace-layout-mobile`（390 宽）。
- 现有 e2e 流程（含手机流程、定位流程、分段识别、编辑自动保存）全部继续通过；`node web/tests/verify.cjs` 与全部 `*.test.cjs` 通过；后端不改。沙箱起不了浏览器时交 Claude 运行，在结果写明。
- `docs/CONTRACT-v2.md` 第 6 节「前端行为要点」补一条作业台布局与连续滚动说明（不新增修订号，写在修订 15 下作为补充条目）。

## 产出与回话

- 每 3 步写 `qa/dispatch/T23-workspace-layout.progress.md`；取舍记「裁决：决定；理由；错了代价」。
- 结果写到 `--out` 指定文件：结论、改动文件:行号、id 变更表、测试命令与结果、未验证项。不贴源码。

## 文件归属

可改：`web/index.html`、`web/workspace.js`、`web/workspace.css`、`web/responsive.css`、`web/app.js`（仅与移动按钮相关的事件绑定）、`web/upload.js`（仅 retry-upload 位置相关）、`web/tests/e2e-prototype.cjs`、`web/tests/e2e-mobile.cjs`、`web/tests/verify.cjs`（仅补断言）、`web/tests/workspace.test.cjs`、`docs/CONTRACT-v2.md`。

禁碰：`server/`、`web/vendor/`、`web/core.js`（除非连续滚动必须新增纯函数，新增须带单测）、`qa/locate/`、`config.json`、`.claude/`、`dist/`。

## 边界

- 不引第三方库，classic script，Chrome/Edge 80+；不整站改风格，只动作业台。
- 用户数据一律 textContent 或经 DOMPurify。不提交、不推送。
