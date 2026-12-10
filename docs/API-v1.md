# OCR 对外接口 v1

行内系统可把一份材料的页图一次提交，保存响应中的任务号，再按任务号等待或查询识别结果。接口和网页共用模型、材料类别和识别队列。PDF 可整份提交，由服务器拆页（服务器未装 PDF 组件时返回 PDF_NOT_SUPPORTED，需调用方先转成图片）。

## 连接与身份验证

向管理员取得服务地址和本系统的接口密钥。生产接入使用 HTTPS。所有路径都以 `/api/v1` 为前缀，每次请求都带 `Authorization: Bearer <接口密钥>`。密钥形如 `ocrk_<8位公开编号>_<随机串>`，仅在新建或更换时显示一次。换钥后，上一把密钥可再使用 24 小时。停用或到期后，新旧密钥均会收到 401。请将密钥保存在调用系统的凭据配置中。

| 方法和路径 | 参数 | 成功响应 |
| --- | --- | --- |
| POST /jobs | 单页图片或下述 JSON 材料 | `{ok:true,job}` |
| GET /jobs/{id} | 可选 `wait=0..30`，单位为秒 | `{ok:true,job}` |
| GET /jobs | 必填 `external_id` 查询参数 | `{ok:true,job}` |
| POST /jobs/{id}/cancel | 无需请求体，取消尚未完成的页 | `{ok:true,job}` |
| DELETE /jobs/{id} | 按任务号软删除 | `{ok:true}` |
| GET /categories | 无参数 | `{ok:true,items:[{id,name,description}]}` |

## 提交

单页直传使用图片字节作为请求体，设置对应的 `Content-Type`，并将 `name`、可选的 `external_id` 和 `category` 放在查询串中。含中文或特殊字符的查询参数须作 URL 编码。

多页提交使用 `Content-Type: application/json`。按原件页序排列 `pages`，`data` 只放标准 Base64 编码内容。每页可单独选择 `image/jpeg`、`image/png` 或 `image/webp`。图片内容须与声明类型一致。页数、单页大小、各页解码后的总字节数受管理员运行参数限制。

```json
{
  "name": "开户申请",
  "external_id": "CRM-001",
  "category": "智能识别",
  "pages": [
    {"mime": "image/png", "data": "<第一页图片的Base64>"},
    {"mime": "image/jpeg", "data": "<第二页图片的Base64>"}
  ]
}
```

PDF 整份提交与单页直传相同：请求体为 PDF 文件原始字节，`Content-Type: application/pdf`，参数放查询串。服务器检查文件大小、页数上限和当日页数额度后立即返回任务号，随后在后台逐页拆成图片，拆出一页识别一页。拆分期间 `job.status` 为 `splitting`，`pages` 中尚未拆出的页为 `waiting`。加密 PDF 返回 400 `PDF_ENCRYPTED`，损坏的 PDF 返回 400 `PDF_INVALID`。拆分中途失败时，已拆出的页照常识别，其余页为 `failed`，错误码为 `PDF_SPLIT_FAILED` 或 `PDF_SPLIT_TIMEOUT`，任务最终为 `partial` 或 `failed`。JSON 多页提交不接受 `application/pdf`。

`external_id` 最多 100 字。建议在首次提交前生成并保存。网络超时后用同一流水号重试，服务返回原任务，页数只计一次。流水号在本调用方内唯一。软删除后仍保留流水号，用原流水号查询或重提将返回 404。省略类别时按“图片”处理。也可填写启用的类别名或“智能识别”。智能分类达到阈值时按类别选模型；低于阈值或分类失败时使用通用模型，类别为“其他材料”（管理员未启用该类别时为“未分类”），候选保存在结果中。

也可用 `category_code` 按类别编码指定类别（JSON 字段或查询串），同时给出时优先于 `category`。编码须属于启用中的类别，否则返回 400 `BAD_REQUEST`。系统预置九类材料的编码如下，管理员自建类别的编码以「材料类别」页为准：

| 编码 | 类别 | 编码 | 类别 |
|---|---|---|---|
| `certificate` | 证照证件 | `trade_document` | 贸易单据 |
| `bank_statement` | 银行流水 | `business_form` | 业务表单 |
| `voucher` | 票据凭证 | `general_document` | 通用文档 |
| `financial_statement` | 财务报表 | `other` | 其他材料 |
| `contract` | 合同协议 | | |

返回的 `job.category_code` 为最终类别的编码，无编码时为 `null`。

可选 `layout` 指定是否走复杂版面模式（先做版面分析再逐块识别，适合表格多、多栏、表单类材料）。JSON 提交填布尔值，查询串填 `true`、`false`、`1` 或 `0`。省略时按材料最终类别的默认设置；管理员未启用版面分析服务时按常规识别。取值无效返回 400 `BAD_REQUEST`。返回的 `job.layout_mode` 为本任务实际采用的模式。

## 等待与读取

默认立即返回当前状态。指定 `wait=30` 后，任务结束即返回，30 秒内仍未结束则返回当前进度，可继续用同一任务号等待。每个调用方最多同时挂起 10 个查询，第 11 个直接返回当前状态。一次等待超时仍是 HTTP 200。

```json
{
  "ok": true,
  "job": {
    "id": 1024, "external_id": "CRM-001", "name": "开户申请",
    "status": "done", "category": "其他材料", "category_code": "other", "layout_mode": false,
    "classification": {"source":"fallback","p":0.62,"candidates":[{"category":"开户","p":0.62,"reason":"首页含申请人信息"}]},
    "pages": [{"page_no":1,"status":"done","text":"示例正文","error_code":null,"error_message":null}],
    "text": "示例正文", "created_at": "2026-11-29T10:00:00+08:00", "finished_at": "2026-11-29T10:00:12+08:00"
  }
}
```

| job.status | 调用方处理 |
| --- | --- |
| splitting | 服务器正在把 PDF 拆成页图，已拆出的页已开始识别 |
| queued | 已接收，等待识别资源 |
| classifying | 正在判断材料类别 |
| running | 页识别已开始，继续等待 |
| done | 全部页成功，可读取全文 |
| partial | 已结束。逐页检查失败、空页或截断情况 |
| failed | 全部页失败。查看各页错误 |
| cancelled | 全部页已结束且至少一页已取消。可读取已完成的页 |

有页正在识别，或已结束的页和排队页并存时，任务状态为 running。全部页已结束后，有取消页则返回 cancelled，全部成功为 done，全部失败为 failed，其余情况为 partial。

`pages` 按页序返回；`text` 用空行连接各页文本，保留 Markdown。页状态包括 waiting、queued、recognizing、done、empty、truncated、failed、cancelled。页错误详情在 `error_code` 和 `error_message`。任务结束前 `finished_at` 为 null。未提供流水号时 `external_id` 为 null。分类判断期间 source 可为 null。分类来源 `user` 表示提交时选定或省略类别，`model` 表示自动选定，`fallback` 表示转通用识别。第一候选概率 `p` 范围为 0 到 1，缺少概率时为 null。

## 配额和错误

管理员可限制单个 IP 或网段。启用 trusted_proxy 时，服务使用 X-Forwarded-For 中第一个来源地址；其他情况下使用连接对端地址。

默认每分钟 60 次请求，按最近 60 秒滑动统计。每日默认可提交 2000 页，按服务器自然日计算。每个调用方同时识别页数默认取全局页识别并发数的一半，向下取整且至少为 1；达到上限的页在队列中等待。

错误体采用 `{"ok":false,"error":{"code":"...","message":"...","retryable":false}}`。

| HTTP | error.code | 处理 |
| --- | --- | --- |
| 400 | BAD_REQUEST | 检查参数、类别、Base64、图片类型与文件头 |
| 400 | PDF_ENCRYPTED / PDF_INVALID | 解除 PDF 密码，或确认文件完整 |
| 400 | PDF_NOT_SUPPORTED | 服务器未装 PDF 组件，改为逐页提交图片 |
| 401 | API_KEY_INVALID | 核对 Bearer 头，并向管理员确认密钥、启用状态和到期时间 |
| 403 | IP_NOT_ALLOWED | 核对服务看到的来源地址及允许网段 |
| 404 | NOT_FOUND | 核对任务号、业务流水号及所属调用方 |
| 413 | TOO_LARGE | 减少页数、压缩图片或拆分材料 |
| 429 | RATE_LIMITED | 按响应头 Retry-After 的秒数等待后重试 |
| 429 / 503 | BUSY | 系统维护或资源繁忙，稍后重试 |
| 507 | DISK_FULL | 联系管理员检查数据目录空间 |
| 500 | INTERNAL | 保存任务号或业务流水号，联系管理员 |

## curl 调用

以下示例使用 shell 环境变量 `OCR_BASE`（例如本机服务根地址）和 `OCR_KEY`（管理员发放的密钥）。

```sh
curl -H "Authorization: Bearer $OCR_KEY" "$OCR_BASE/api/v1/categories"
curl -H "Authorization: Bearer $OCR_KEY" -H "Content-Type: image/png" \
  --data-binary @a.png "$OCR_BASE/api/v1/jobs?name=a.png&external_id=CRM-001"
curl -H "Authorization: Bearer $OCR_KEY" -H "Content-Type: application/pdf" \
  --data-binary @contract.pdf "$OCR_BASE/api/v1/jobs?name=contract.pdf&external_id=CRM-002"
curl -H "Authorization: Bearer $OCR_KEY" -H "Content-Type: application/json" \
  --data-binary @material.json "$OCR_BASE/api/v1/jobs"
curl -H "Authorization: Bearer $OCR_KEY" "$OCR_BASE/api/v1/jobs/1024?wait=30"
curl -H "Authorization: Bearer $OCR_KEY" "$OCR_BASE/api/v1/jobs?external_id=CRM-001"
curl -X POST -H "Authorization: Bearer $OCR_KEY" "$OCR_BASE/api/v1/jobs/1024/cancel"
curl -X DELETE -H "Authorization: Bearer $OCR_KEY" "$OCR_BASE/api/v1/jobs/1024"
```

## Python 调用

以下代码直接提交图片并等待一次。需要持续等待到结束时，可运行随附的标准库示例，它会打印任务号、逐页状态及文本。

```python
import json
import os
from pathlib import Path
from urllib.request import Request, urlopen

url = os.environ["OCR_BASE"].rstrip("/") + "/api/v1/jobs"
auth = {"Authorization": "Bearer " + os.environ["OCR_KEY"]}
request = Request(url + "?name=a.png&external_id=CRM-001", data=Path("a.png").read_bytes(),
                  headers=dict(auth, **{"Content-Type": "image/png"}))
with urlopen(request, timeout=60) as response:
    job = json.load(response)["job"]
with urlopen(Request(url + "/{}?wait=30".format(job["id"]), headers=auth), timeout=40) as response:
    print(json.load(response)["job"])
```

```sh
python qa/api/example_client.py --base http://127.0.0.1:8765 --key "$OCR_KEY" --image a.png --category 智能识别 --wait 30
```
