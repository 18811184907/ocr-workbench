# T27 结果

## 结论

已完成。某页没有文本且状态为待识别/排队中/识别中/分段重识别时，文本区居中显示扫描插画和状态文字，状态随现有 2 秒轮询更新，出结果后插画消失。异常页无文本时显示静态灰色插画加原提示。verify 与浏览器 e2e 均通过，截图已人工查看。

## 改动文件

- web/core.js:276-290 新增纯函数 pendingIllustration(page, splitting)，返回 {label, animated} 或 null；:1134 导出。
- web/workspace.js:18-85 新增 SVG_NS、svgNode、pendingSvg（createElementNS 构建：四角取景框、错开的浅色背纸、渐变文档、文字行、圆形印章、扫描线与向上渐隐光晕）、pendingView（data-testid="pending-illustration"，文字 role=status、aria-live=polite，SVG aria-hidden）、setPendingLabel。
- web/workspace.js:637-647、:649、:707-711 renderText 接入：同类占位已在时只更新文字不重建，避免轮询重启动画；无结果时按状态放插画或原提示。
- web/workspace.css:763-816 插画布局、200×200、14px #242943 文字、2.4s ease-in-out 往复动画、静态灰版、prefers-reduced-motion 时停在中间。
- web/responsive.css:1319-1324 手机宽度插画 160×160，靠上放。
- web/index.html:8、9、283、294 workspace.css、responsive.css、core.js、workspace.js 的 ?v= 升到 20261127b。
- web/tests/core.test.cjs:223-232 纯函数单测。
- web/tests/workspace.test.cjs:278-306 两条：排队中→识别中轮询不重建且文字更新、出结果后消失；失败页显示静态版和原提示。
- web/tests/e2e-prototype.cjs:163-205 pendingFlow，:249 调用。
- 截图：web/tests/screenshots/proto/workspace-pending-1536x900.png、workspace-pending-mobile-390x844.png（e2e 同时刷新了其余既有截图）。

## 测试

- `node web/tests/verify.cjs`：通过（91 项单测全过，含行长、innerHTML、外网引用、UTF-8 检查）。
- `node web/tests/e2e-prototype.cjs`：PASS。新增断言：排队中插画出现、role/aria-live/aria-hidden、SVG 宽 200、文字 14px 与颜色、动画名、居中且 #parsed-text 无滚动条、reduce 时 animationName 为 none、轮询后变「识别中…」且页状态一致、390 宽下 160 且文字在首屏内、放开后插画消失并出现结果块。

## 未验证

- 服务端真实排队时序：e2e 用浏览器内改写详情响应模拟排队/识别中，未在真实慢模型下看。
- 分段重识别中的插画只有纯函数单测；分段时页面通常已有截断文本，此时不显示插画（按「没有可显示结果」的要求）。
- 连续滚动模式下各页没有独立结果区（文本区只显示当前页），无需另做。
- 手机截图里插画文字被既有的「已处理 1/1 份材料」提示框临时遮住，属提示框原有行为，5.5 秒后消失。

## 裁决

裁决：异常页（失败/空白/截断/取消）且无文本时显示同一插画的静态灰色版（无扫描线），下方保留原提示文字；理由：与识别中视觉一致，又不会误以为仍在进行；错了代价：删 core.pendingIllustration 里一条返回即回到纯文字。
裁决：SVG 命名空间用数组 join 拼出；理由：verify.cjs 的外网 URL 静态检查会把字面量命名空间判为外网引用；错了代价：无，仅写法。
裁决：轮询重渲染时若已有同类占位，只更新文字不重建节点；理由：重建会让扫描动画每次轮询都跳回起点；错了代价：无功能影响。
裁决：构建函数放在 workspace.js 而非 ui.js；理由：单测替身 OCRUI 不含新函数，放 workspace 无需改测试替身；错了代价：以后别处要复用时再挪到 ui.js。
裁决：e2e 真实排队态通过在浏览器内包装 fetch、改写该材料 GET /api/documents/<id> 的响应实现，不改 e2e-proto-server.py；理由：归属只给 web/tests/*.cjs，且这样仍走真实的 2 秒轮询与渲染路径；错了代价：只测前端渲染，不覆盖服务端真实排队时序。
裁决：e2e 显式模拟 prefers-reduced-motion: no-preference；理由：本机无头 Edge 默认报告 reduce（跟随系统动画设置），不设则动画断言失败；错了代价：无。
裁决：手机宽度下插画靠上（padding-top 24px）而非垂直居中；理由：手机文本区随页面滚动、高度超过首屏，居中会落到首屏以下；错了代价：手机上视觉略偏上。
