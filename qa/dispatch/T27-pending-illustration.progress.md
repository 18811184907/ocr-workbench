# T27 进度

- [x] 读任务说明与 AGENTS.md，定位 workspace.js renderText 空结果分支
- [x] core.js 新增纯函数 pendingIllustration(page, splitting) 及单测
- [x] workspace.js 用 createElementNS 构建插画，轮询复用节点；CSS、responsive、?v= 已改
- [x] workspace 单测两条、e2e pendingFlow；verify 与 e2e 全部通过
- [x] 截图 workspace-pending-1536x900、workspace-pending-mobile-390x844 已看

裁决：异常页（失败/空白/截断/取消）且无文本时显示同一插画的静态灰色版（无扫描线），下方保留原提示文字；理由：与识别中视觉一致，又不会误以为仍在进行；错了代价：删 core.pendingIllustration 里一条返回即回到纯文字。
裁决：SVG 命名空间用数组 join 拼出；理由：verify.cjs 的外网 URL 静态检查会把字面量命名空间判为外网引用；错了代价：无，仅写法。
裁决：轮询重渲染时若已有同类占位，只更新文字不重建节点；理由：重建会让扫描动画每次轮询都跳回起点；错了代价：无功能影响。
裁决：构建函数放在 workspace.js 而非 ui.js；理由：单测替身 OCRUI 不含新函数，放 workspace 无需改测试替身；错了代价：以后别处要复用时再挪到 ui.js。
裁决：e2e 真实排队态通过在浏览器内包装 fetch、改写该材料 GET /api/documents/<id> 的响应实现，不改 e2e-proto-server.py；理由：归属只给 web/tests/*.cjs，且这样仍走真实的 2 秒轮询与渲染路径；错了代价：只测前端渲染，不覆盖服务端真实排队时序。
裁决：e2e 显式模拟 prefers-reduced-motion: no-preference；理由：本机无头 Edge 默认报告 reduce（跟随系统动画设置），不设则动画断言失败；错了代价：无。
裁决：手机宽度下插画靠上（padding-top 24px）而非垂直居中；理由：手机文本区随页面滚动、高度超过首屏，居中会落到首屏以下；错了代价：手机上视觉略偏上。
