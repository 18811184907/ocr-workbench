# 任务 A1：字段抽取与校验模块 `web/fields.js`

工作目录 `e:\大模型\OCR\ocr-app`。先读 `AGENTS.md`（编码规则强制）、`docs/UPGRADE-R5.md`、`docs/VISUAL-SPEC.md` 第三节、`web/core.js`（已有金额大写解析、证件号校验、核对提示，能复用就复用，不要重复实现）。

## 目标

新建 classic script `web/fields.js`，挂全局 `OCRFields`（同时 `if(typeof module!=='undefined')module.exports=...` 供 node 测试），依赖 `OCRCore`（node 下 require `./core.js`）。纯函数，不碰 DOM。

1. `templates`：按类别的字段定义 `{key,label,synonyms[],type}`，type ∈ text/amount/amountUpper/date/account/idcard/name/phone。
   - 业务凭证：流水号、交易日期、付款人户名、付款账号、付款行、收款人户名、收款账号、收款行、金额（小写）、金额（大写）、用途/摘要。同义词至少覆盖：付款人/付款单位/付款方/汇款人/出票人；收款人/收款单位/收款方；账号/帐号/卡号/账户；金额/小写金额/交易金额/人民币；大写/金额大写；日期/交易日期/记账日期/转账日期。
   - 身份证：姓名、性别、民族、出生、住址、公民身份号码、签发机关、有效期限。
   - 合同：合同编号、合同名称、甲方、乙方、合同金额、签订日期、履行期限。
   - 财务报表：报表名称、编制单位、报表期间、单位（元/万元）、币种。
   - 未分类：无固定字段，自动提取 `键：值` / `键:值` / 表格两列形式的键值对（最多 30 个）。
2. `extract(text, category, pages?)`：返回 `[{key,label,value,page,source:'auto',status,message}]`。支持「键：值」同行、键值分行、Markdown 表格单元格（键在左格值在右格）、全角半角冒号与空格变体。`pages` 为每页文本数组时记录字段所在页（0 基）。没找到的字段 value 为空、status `missing`。
3. `validate(fields, category)`：逐字段给 status `ok|warn|missing` 与中文 message，并加跨字段规则：
   - 小写与大写金额不一致 → 两个字段都 warn（复用 core）。
   - 证件号校验位错误 warn；证件号中的出生日期与「出生」字段不一致 warn；第 17 位性别与「性别」不一致 warn。
   - 日期非法（如 2月30日）或晚于今天 warn；有效期限已过期 warn（`今天` 用参数注入便于测试）。
   - 账号去空格后非 8–30 位数字 warn；16–19 位时 Luhn 不通过给「卡号校验未通过，请核对」warn（提示性）。
   - 付款账号与收款账号相同 warn。
4. `parseTables(markdown)`：解析 Markdown 表格为 `[{header:[],rows:[[]]}]`，处理首尾竖线缺省、转义竖线 `\|`、对齐行；另解析简单 HTML `<table>`（模型可能输出 HTML 表格）——用正则/状态机，不依赖 DOM。
5. `toRecord(fields)`：`{label: value}` 对象，供导出。

## 完成定义

1. 新增 `web/tests/fields.test.cjs`，至少 25 个用例：每个类别正例、同义词、分行键值、表格内键值、各校验规则正反例、HTML 表格、转义竖线、空文本。
2. `verify.cjs` 会自动收录 `*.test.cjs`，不要改它；`node web/tests/verify.cjs` 全部通过（原 24 项保持通过）。
3. 中文文件通过 `???` 自检。
4. 每 3 步追加 `.dispatch/r5-a1.progress.md`，裁决写「裁决：决定；理由；错了代价」。
5. 回话只写结论、文件:行号、测试结果、裁决、遗留，不贴源码。

## 文件归属

- 可写：`web/fields.js`（新建）、`web/tests/fields.test.cjs`（新建）。
- 禁碰：其他所有文件，尤其 `web/app.js`、`web/core.js`（需要 core 新增函数时在回话里写明，不要自己改）、`web/results.js`（另一执行者在写）、`index.html`。

## 边界

不引入库，不做网络请求，不写 DOM。
