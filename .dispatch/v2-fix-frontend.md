# 任务 V2 返工-前端（衔接审查）

工作目录 `e:\大模型\OCR\ocr-app`。先读 `AGENTS.md`、`docs/CONTRACT-v2.md`（**第 7 节修订 2、3**）、`.dispatch/v2-frontend.progress.md`。后端由另一执行者同时按修订 3 返工（版本号语义、核对放行、健康检查、配额与新错误码 `QUOTA_EXCEEDED`、`DISK_FULL`、`TOO_MANY_ATTEMPTS`）。

## 必修（文件:行号为审查时位置，仅供定位；每条补单测或 e2e 断言）

### 高
1. **材料级保存 409**（`workbench.js:7,36-37`）：`normalize` 的 `keep` 不再保留 `version`，始终采用服务器最新材料 version；材料级保存遇 409 时用响应中的 `error.document.version` 自动重放一次（只重放字段、清单、类别、名称），仍冲突才提示。
2. **取消后重试卡住**（`workbench.js:45,53-54`、`app.js:25,28`）：取消时清掉该材料的 `failedUploads` 并令 `uploadTotal=uploaded`；上传阶段收到 409（页已取消）按「已取消」处理，不计失败；重试时服务器返回 `waiting` 且本地有该页 blob → 重新放入上传队列，无 blob → 显示「需重新导入」。
3. **刷新后遗留 waiting 页**（`workbench.js:12,41-44`、`sync.js:40`）：无本地 blob 的 waiting 页显示「上传未完成，需重新导入或取消」，取消按钮按服务器状态启用（材料含 waiting/queued 即可取消）；只剩这种页时停止轮询。
4. **补全后核对**（`core.js:6`）：按修订 3，空结果/截断页文本非空且确认「已对照原件」时提交 `acknowledged_warnings=true`；不再依赖仅存于本地的 `supplemented`（刷新后状态由服务器页状态与文本推导）。

### 中
5. **刷新后字段为空**（`workbench.js:42`、`app.js:130`）：`load` 时对已完成、有模板、`fields` 为空的材料补抽取并保存。
6. **blob 不释放**（`workbench.js:12,45,52`、`app.js:27`）：上传成功后 `p.blob=null`，预览从服务器取图；PDF 改为边渲染边上传（渲染一页入队一页），峰值内存不随页数线性增长。
7. **历史详情下导入仍可用**（`v2.js:13`、`app.js:25,31,42`）：`detail` 视图下禁用拖放、粘贴、导入按钮；点左侧当前作业材料先退出历史详情。
8. **管理页最近错误显示 `[object Object]`**（`admin.js:118`）：显示 `last_error.code` 中文名与本地时间；`last_ok_at` 格式化。
9. **轮询失败刷屏**（`workbench.js:40`、`app.js:21`）：同类消息去重，消息区最多保留 5 条；连续失败指数退避（1.5 s → 最长 30 s），恢复后复位并提示「已恢复连接」。
10. **离开页面丢最后编辑**（`app.js:50`）：`pagehide`/`visibilitychange(hidden)` 时用 `fetch(...,{keepalive:true})`（带 `X-OCR-Request: 1`）立即发出待保存内容。
11. **新错误码中文提示**：`QUOTA_EXCEEDED`「本次作业材料或页数已达上限，请先结束作业」、`DISK_FULL`「服务器存储空间不足，请联系管理员」、`TOO_MANY_ATTEMPTS`「尝试过于频繁，请稍后再试」。

### 低（界面）
12. 历史与管理视图隐藏作业台流程概览条（`.overview`）与暂停/预计剩余。
13. 审计「详情」列（`admin.js:105`）按动作格式化为中文：`text_edit`「字符 a→b，增 x 行、删 y 行」，`export`「格式 TXT，已脱敏/未脱敏」，`fields_update`「付款账号：6222…→6228…」，`image_purge`「清理原件 n 页」，`login_failed`「密码错误」等；未知结构降级为「键：值」列表，不显示原始 JSON。导出 CSV 也用同样的中文说明列（保留原始 JSON 列在最后）。

## 完成定义

1. `node web/tests/verify.cjs` 全部通过；原有断言保留（因语义变化改写须在回话中说明）。
2. `web/tests/e2e-v2.cjs` 补走查：识别进行中改类别不出现冲突；取消上传后重试恢复上传；空结果页补全后可核对；历史详情下拖放/粘贴无效；管理与历史视图无概览条；审计详情列不含 `{`。（后端同时在改，脚本写好即可，由 Claude 合流后运行。）
3. 所有含中文的文件通过 `???` 自检。
4. 每 3 步追加 `.dispatch/v2-fix-frontend.progress.md`，裁决写「裁决：决定；理由；错了代价」。
5. 回话只写结论、改动文件:行号、测试结果、裁决、契约问题、遗留。

## 文件归属

- 可写：`web/**`（`web/vendor/` 除外）。
- 禁碰：`server/**`、`deploy/**`、`docs/**`、`AGENTS.md`、`README.md`、`config.example.json`、`.dispatch/` 下说明文件、上级目录。
