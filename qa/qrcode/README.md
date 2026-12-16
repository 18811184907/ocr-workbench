# 二维码定位验证

定位验证离线运行。检测模块已接入识别流程，不解码。真实页只读。输出目录可能含证照缩略图和原图文件名，请勿提交或外发。复跑会覆盖同名结果，以当次报告链接为准。

## 运行

在仓库根目录执行。主进程需要已有的 Pillow、NumPy、带 QRCodeEncoder_create 和 detectMulti 的 OpenCV、宋体及本机 demo 目录。子进程使用 dist/OCR-Workbench 下的便携 Python 3.8 和 lib，优先加载仓库的 server。脚本不安装软件，不修改运行环境。

标准验证会生成 480 张合成页并读取全部指定真实页。磁盘临时文件在 out 下，长时间运行会占用 CPU。

```powershell
python -B qa/qrcode/bench.py
```

如果本机无法导入 OpenCV，可显式指定已有的 qrcode-terminal 编码模块做补充验证。这种模式不提供 OpenCV 对照，不能替代标准验收。

```powershell
python -B qa/qrcode/bench.py --fallback "D:/Program Files/nodejs/node_modules/npm/node_modules/qrcode-terminal/vendor/QRCode"
```

以下命令分别执行便携环境的新增测试和默认环境的后端回归。默认环境缺少可选依赖时，新增测试整类跳过。

```powershell
dist/OCR-Workbench/runtime/python.exe -B -c "import sys;sys.path[:0]=['.', 'dist/OCR-Workbench/lib'];import unittest;unittest.main(module=None,argv=['test','server.tests.test_qr_detect','-v'])"
python -m unittest discover -s server/tests
```

## 样本与统计

- 固定随机种子 20261214。背景用宋体绘制中文段落，尺寸为 900×1100、1400×1800、2560×2560，每类各 10 页。小码模块为 2 或 3 像素，其余为 4 至 8 像素。每张多码页含 2 至 4 个真码。
- 高斯模糊半径分别为 0.8、1.6、2.6 像素。旋转按每 12 度一区间随机取角，覆盖整圈。JPEG 质量参数为 8 至 20。正文与码间留 1 至 2 个模块，表格线与码边间留 3 个模块。
- 生成器去掉外部静区，按贴入位置及旋转后画布计算轴对齐真值框。营业执照按 2560×2560 原图人工量取，码区为 (1070,1544) 至 (1160,1634)。其余 samples/real 页按指定无码页统计。demo 递归读取 jpg、jpeg、png，保留重复页，每个检出框均出图待判。
- 按交并比从高到低一对一匹配，IoU ≥ 0.5 命中。同一真码的多余框计误检。检出率按命中码数除以真码数。对照使用与本模块相同的真值，detectMulti 不参与标注。
- 单页耗时从图像加载完毕起算，包含转为单通道亮度图、缩放和定位。按原始尺寸分档，p95 取升序第 ⌈0.95×页数⌉ 项。每页测一次，系统负载会影响耗时。
- out/report.md 列统计和逐项标注图，out/records.json 保存逐页像素框、耗时及来源。绿框为真值，红框为检出。编号从 0 开始。

## 适用范围

按定位图形估计二维码方向、边长和第四角。对角线校验在旋转后的模块坐标中进行。位置分数反映几何吻合程度，未经概率校准。长边最多取 3200 像素，每尺度最多保留 80 个候选中心。极小码、重度模糊、低对比度、反色、遮挡或明显透视可能漏检。局部阈值使用 Pillow 的公开接口 `ImageChops.subtract`，升级 Pillow 时需复验。

## 识别前后对比

使用便携 Python 读取 demo 配置及只读模型库。配置路径取环境变量 `QR_DEMO_CONFIG`，未设时用 `samples/config.json`，也可用 `--config` 指定。bench.py 的演示页图目录取 `QR_DEMO_IMAGES`，未设时用 `samples/demo/`。模型编号 0、1、3、4 分别对应内置模型、GLM、Qwen 和版面分析。桩模式拦截网络，只检验处理流程。

```powershell
dist/OCR-Workbench/runtime/python.exe -B qa/qrcode/compare.py --stub qa/qrcode/samples/real/license-qr.jpg
```

经授权后将 `--stub` 改为 `--live` 会把图片分别发送给选定服务，可能产生费用。图片路径可列多个，末尾加 `--models 0 4` 可限制模型。每组先关闭检测、遮盖、附加规则及文字后备规则，再启用完整处理。两次均沿用图片裁边逻辑，耗时含图像处理、请求和结果整理。编号按输入顺序从 1 开始，差异和毫秒数写入 `out/compare/` 下的同名文件，重复运行会覆盖。差异可能包含原文，请勿提交或外发。
