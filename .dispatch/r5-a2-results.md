# 任务 A2：结果汇总、导出、脱敏与留痕模块 `web/results.js`

工作目录 `e:\大模型\OCR\ocr-app`。先读 `AGENTS.md`（编码规则强制）、`docs/UPGRADE-R5.md`、`.dispatch/frontend-r5.md`（结果视图需求，本任务只做其中的纯逻辑）、`web/core.js` 与 `web/app.js` 中文档对象的结构（`docs` 数组里每份材料的字段：name、category、pages[].text/status/finish_reason、reviewed、exported 等，以及 `status(d)` 的判定）。

## 目标

新建 classic script `web/results.js`，挂全局 `OCRResults`（node 下 `module.exports`），纯函数，不碰 DOM。依赖 `OCRCore`（核对提示计数复用 core）。

1. `summarize(docs)`：总份数、总页数、已核对、待核对、需处理（任一页失败/截断/空）、有警告（核对提示含 warning）、已导出。
2. `rows(docs)`：结果表行模型 `{id,name,category,pages,recognition,review,hints:{amount,date,account,idcard,total},warnings:[原因],exported,excerpt}`，excerpt 为首个非空页前 40 字（去换行）。
3. `filterRows(rows,{status,query})`（status ∈ all/pending/reviewed/needs/warning）、`sortRows(rows,key,dir)`（name 用 `localeCompare(..,'zh-CN')`）。
4. 导出生成器（返回字符串，下载由界面做）：
   - `toCSV(rows, columns)`：UTF-8 BOM、CRLF、逗号/引号/换行转义；以 `= + - @ \t \r` 开头的单元格前加 `'` 防公式注入。
   - `toMarkdown(doc)`：按页 `## 第 n 页` + 文本。
   - `toJSON(doc,{fields,audit})`：`{name,category,pages:[{page,text,status}],fields,audit,exportedAt}`，2 空格缩进。
   - `toTablesCSV(tables)`：多张表之间空一行并加「表 n」标题行。
   - `fileName(base, ext, date)`：去掉非法文件名字符，形如 `名称_YYYYMMDD_HHmm.ext`。
5. 脱敏 `mask(text, options)`：身份证号保留前 6 后 4；银行账号/卡号（8–30 位数字，可含空格）保留后 4；手机号保留前 3 后 4；可选姓名（仅对传入的已知姓名列表脱敏，保留姓）。返回脱敏后文本与命中计数。
6. 留痕：
   - `diffLines(original, edited)`：基于 LCS 的行级差异 `[{type:'same'|'add'|'del',text}]`，行数超过 2000 时退化为整体替换以免卡顿。
   - `createAudit()` 返回 `{add(entry), list(), clear()}`，entry `{time, doc, page, action, detail}`，action ∈ import/recognize/retry/edit/restore/field-edit/confirm/export/remove/region-recognize；`toText(list)` 生成可读记录。

## 完成定义

1. 新增 `web/tests/results.test.cjs`，至少 25 个用例：汇总各状态、筛选排序、CSV 转义与公式注入、BOM、文件名、脱敏四类与误伤（金额、日期不应被当成账号——要求数字串前后不能紧邻小数点、逗号分隔的金额格式不脱敏）、差异算法增删改、超大文本退化、审计记录。
2. `verify.cjs` 会自动收录 `*.test.cjs`，不要改它；`node web/tests/verify.cjs` 全部通过。
3. 中文文件通过 `???` 自检。
4. 每 3 步追加 `.dispatch/r5-a2.progress.md`，裁决写「裁决：决定；理由；错了代价」。
5. 回话只写结论、文件:行号、测试结果、裁决、遗留，不贴源码。

## 文件归属

- 可写：`web/results.js`（新建）、`web/tests/results.test.cjs`（新建）。
- 禁碰：其他所有文件，尤其 `web/app.js`、`web/core.js`（需要 core 新增函数时在回话写明）、`web/fields.js`（另一执行者在写）、`index.html`。

## 边界

不引入库，不做网络请求，不写 DOM。
