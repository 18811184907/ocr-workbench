# 任务：二维码检测模块与技术验证（阶段 1，只验证不集成）

项目：e:\大模型\OCR\ocr-app。先读 AGENTS.md 与 docs/plans/2026-12-14-qrcode.md。

## 目标

写一个只用 Pillow 与 Python 标准库的二维码**定位**模块（不解码），并用验证脚本证明它在各类场景下检得准、误检少、够快。本阶段**不接入**任何识别流程。

## 完成定义

1. `server/qr_detect.py`
   - 兼容 Python 3.8 语法；Pillow 只能经 `from . import pdf_render` 的 `pdf_render.image_module()` 取得，`pdf_render.available()` 为假时 `detect` 直接返回空列表。不得 `import PIL`、numpy、cv2。
   - 接口：`detect(image)`，参数为 Pillow Image（任意模式），返回 `[dict(box=[x0, y0, x1, y1], score=float)]`，box 为 0–1 原图比例、轴对齐外接框（旋转码取外接框）；另提供 `detect_bytes(raw)` 便捷函数（解码失败返回空列表并记 warning）。
   - 方法：灰度 → 缩放到合适尺寸（多尺度，兼顾小码与速度）→ 局部自适应二值化 → 行扫描找 1:1:3:1:1 定位图形 → 纵向（及对角）交叉校验 → 聚类中心 → 三个定位图形组成近似直角等腰三角形、模块尺寸相近才成码 → 由三中心与模块尺寸推出码的外接框（补第四角，外扩约 4 个模块的静区内侧到码边）。逐像素 Python 循环要控制量：可用 `Image.getdata`/`tobytes` 后按字节串、正则找游程等方式提速。
   - 去重：同一码多尺度、多组合只输出一个框。
2. `server/tests/test_qr_detect.py`：不依赖 cv2/numpy，用 Pillow 画「三个定位图形＋随机模块」的仿码做单测（检出、旋转、两个码、无码页、复选框行、缺 Pillow 时返回空）。`pdf_render.available()` 为假时整类 skip。
3. `qa/qrcode/bench.py` ＋ `README.md`（验证脚本，可用本机 anaconda 的 cv2、numpy，**只在 qa 中用**）：
   - 用 `cv2.QRCodeEncoder` 生成真码，合成以下场景，每类至少 30 张，真值框由合成过程给出：清晰；模糊（高斯半径分轻/中/重）；任意角度旋转；小尺寸（模块 2–3 像素）；同页多码（2–4 个）；JPEG 低质量压缩；码贴着正文（距文字 1–2 个模块）；码放在表格单元格里。背景用 `qa/qrcode/samples/real/` 下无码真实页图或白纸＋用 `C:/Windows/Fonts/simsun.ttc` 渲染的中文段落。
   - 负样本：`qa/qrcode/samples/real/` 中无码图；用 simsun 渲染的复选框表单（「☐ 是 ☐ 否」、勾选框阵列、带方框的编号格）、印章红圈、密集表格、条形码（cv2 若无条码生成就用 Pillow 画竖条）；以及**全部** demo 真实页图：`<演示目录>/data/images/` 下所有 jpg/png（约 1090 张，只读，可能个别含真码，凡检出都要出图给人工判定）。
   - 真实正样本：`qa/qrcode/samples/real/license-qr.jpg`（营业执照，左下有一个码）。
   - 对照：同时跑 `cv2.QRCodeDetector().detectMulti` 作参考（只报告，不作真值）。
   - 指标：按场景列检出率、漏检数、误检数（IoU ≥ 0.5 判中）；耗时中位数与 p95（按图片尺寸分档，含 2560×2560）；所有误检与漏检各输出一张标注图到 `qa/qrcode/out/`（缩略即可），并在报告里列路径。
   - 报告写 `qa/qrcode/out/report.md`。
4. 达到计划中的门槛；达不到时如实写明差距和原因，不要为过门槛放松真值或判定标准。

## 产出与回话格式

回话只写：结论（是否过门槛）、各场景指标表、耗时、主要裁决、已知局限、文件:行号清单。不贴源码。

## 文件归属与禁碰

只可新建/修改：`server/qr_detect.py`、`server/tests/test_qr_detect.py`、`qa/qrcode/bench.py`、`qa/qrcode/README.md`、`qa/qrcode/out/**`、`qa/qrcode/samples/**`（可放合成样本）。
禁碰其他一切文件，尤其不要改 server/ 下已有模块、web/、.gitignore、docs/。不要 git 提交。

## 边界

- 不新增依赖，服务端代码只用 Pillow ＋ 标准库。
- 真实材料只读；输出只写 `qa/qrcode/out/`（已 gitignore）。
- 每 3 步把进度写到 `.dispatch/qr-phase1.progress.md`；自定取舍记「裁决：决定；理由；错了代价」。
- 跑现有单测确认没被影响：`python -m unittest discover -s server/tests`（Windows，可能需要 4–5 分钟）。
