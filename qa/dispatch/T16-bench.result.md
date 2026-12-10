# T16 交接结果

脚本与离线测试已实现；完成定义尚未全部满足。15 项测试中 14 项通过，PDF 测试及全部文件 dry-run 受当前 Python 未安装 PyMuPDF 限制，交 Claude 在有依赖的环境复验。全过程未调用真实模型、未切分支、未提交。

## 文件与位置

| 文件:行号 | 内容 |
|---|---|
| `qa/bench/bench.py:35` | 原文分节解析、同文件引用、逐页引用，拒绝循环与歧义 |
| `qa/bench/bench.py:94` | 相似度、漏字率；关闭自动忽略重复字符，适合长文本 |
| `qa/bench/bench.py:119` | 图片方向、白底、长边及 PNG/JPEG 规则，逐页 PDF 渲染 |
| `qa/bench/bench.py:153` | SQLite URI `mode=ro` 读取配置，复用项目接口地址拼接规则 |
| `qa/bench/bench.py:175` | 可用时加载 `tidy`，评分前处理，不存在时在报告注明 |
| `qa/bench/bench.py:182` | 线程安全全局调用预算，包含首次请求和重试 |
| `qa/bench/bench.py:198` | 复用 `recognize`，120 秒超时，关闭内部重试，429 外层最多重试 3 次 |
| `qa/bench/bench.py:244` | 每页与组合统计，失败、跳过、未知 token 用量分别记录 |
| `qa/bench/bench.py:276` | JSON 明细、Markdown 耗时排序及准确率差异标记，输出前密钥替换 |
| `qa/bench/bench.py:315` | 命令行入口、预检查、笛卡尔积、离线 dry-run |
| `qa/bench/test_bench.py:1` | 15 项 unittest，生成虚构图片与临时库，仅用假调用 |
| `qa/bench/README.md:1` | 参数、运行方法、指标解释与模拟限制 |
| `.gitignore:25` | 仅新增 `qa/bench/results/` 一行 |
| `qa/dispatch/T16-bench.progress.md:1` | 每批步骤、失败证据、取舍和验证记录 |

## 裁决

- 裁决：429 的 1、2、4 秒退避及重试计入总调用预算；理由：并发时仍严格守住默认 120 次；错了代价：预算耗尽会使部分组合不完整，报告已标记，剩余组合不启动。
- 裁决：组合墙钟排除预处理与组合间暂停，包含排队、调用、评分及退避；理由：比较调用并发的影响；错了代价：不能代表浏览器从上传开始的端到端耗时。
- 裁决：准确率取全部页面相似度平均值，漏字率按原文字符数加权；失败和跳过按空文本评分；理由：避免只统计成功页面造成结果偏高；错了代价：不完整组合的分数受预算影响，最佳组合仅在完整成功结果中比较。
- 裁决：固定 JPEG 质量 0.92，不模拟前端字节超限后的继续降质；理由：派发明确要求固定质量且未给字节阈值；错了代价：大图在浏览器中的实际发送字节可能不同。Pillow/PyMuPDF 与浏览器渲染也有差异，报告和说明均注明。
- 裁决：不保存配置内容、识别正文、原文、图片或错误正文，另对结果中的密钥原值做替换；理由：满足凭据隔离，同时保留逐页指标；错了代价：异常原因只保留固定代码，需在安全环境另行诊断。
- 裁决：不新增 `.codex/portable-checks.json`；理由：派发仅允许修改列出的文件；错了代价：统一 verify 无法运行完整测试，已保留实际单项验证结果。

## Claude 运行命令

以下 PowerShell 命令先复验，再做正式调用。正式实测会把测试图片发往所选模型，并可能产生用量和 429；在已批准的运行环境执行。解释器、演示库和模型编号由本机输入，避免猜测环境路径或把密钥写入命令。

```powershell
Set-Location 'E:\大模型\OCR\ocr-app'
$benchPython = Read-Host '已安装 Pillow 和 PyMuPDF 的 Python 3.12 完整路径'
& $benchPython -m unittest qa/bench/test_bench.py
if ($LASTEXITCODE -ne 0) { throw '离线测试未通过，停止实测' }
& $benchPython qa/bench/bench.py --dry-run
if ($LASTEXITCODE -ne 0) { throw '预处理未通过，停止实测' }
$benchProfileDb = Read-Host '含 model_profiles 表的演示库 ocr.db 完整路径'
$benchProfileId = [int](Read-Host '所选 model_profiles.id')
& $benchPython qa/bench/bench.py --input-dir 'e:/大模型/OCR/测试文件' --reference 'e:/大模型/OCR/测试文件/00-原文对照.md' --profile-db $benchProfileDb --profile-id $benchProfileId --concurrency 2,4,6 --long-edge 2560,2000,1600 --pause 20 --limit-calls 120 --output-dir 'qa/bench/results'
```

默认 11 页 × 9 组合为 99 次首次调用，可容纳 21 次额外重试。PDF 长边默认跟随图片长边，固定 PDF 长边时加 `--pdf-long-edge 2000`。测试库路径未提供；当前仓库 `data/ocr.db` 不含 `model_profiles` 表，不能直接当作正式实测库。

## 验证与未验证项

| 命令或检查 | 实际结果 |
|---|---|
| `python -m unittest qa/bench/test_bench.py` | 退出码 1；15 项中 14 项通过，1 项 `ModuleNotFoundError: fitz` |
| `python qa/bench/bench.py --dry-run` | 退出码 1；完成 6 张图片，在首个 PDF 停止 |
| 排除 PDF 项的离线测试 | 14 项通过，退出码 0；仅作部分证据 |
| 仅图片的 dry-run，覆盖 2560、2000、1600 | 6 张图片 × 3 种长边，共 18 次预处理通过，退出码 0；不代表 PDF 通过 |
| 受控错误替身 | 3 项断言检测到准确率错误；恢复后通过 |
| `python -m unittest discover -s server/tests` | 224 项，跳过 12 项，其余通过，退出码 0 |
| `node web/tests/verify.cjs` | 60 项与静态检查通过，退出码 0 |
| Python 编译、UTF-8 中文自检、`git diff --check` | 通过 |
| `portable-tools/checks.py verify` | 退出码 2，仓库未配置完整测试命令；未修改本次范围以外的配置 |

详细验收命令、退出码与输出见本地 `qa/bench/results/verification.json`，该目录不入版本库。PyMuPDF 安装尝试被运行环境的网络权限阻止，未安装成功；未用替代 PDF 库或假渲染冒充通过。正式模型、真实速度与准确率、浏览器 JPEG 字节一致性及 PDF 渲染结果尚未验证，不能据此选择默认参数。

本次由作者自行复核，无独立审查；未改 `server/`、`web/`、`docs/`、根 `AGENTS.md` 或根 `README.md`。工作区这些位置已有另一任务的并行改动，保留原状。
