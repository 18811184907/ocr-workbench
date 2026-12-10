# T31a 服务器拆分 PDF：后端与对外接口（接续 T31）

工作目录 `e:/大模型/OCR/ocr-app`。完整需求见 `qa/dispatch/T31-server-pdf.md`，现状见 `qa/dispatch/T31-server-pdf.progress.md`。上一轮已经做了一部分，未提交，在工作区里，接着做，不要推倒重来。

**本轮只做 T31-server-pdf.md 的第 1、2、3、5、7 节（后端、子进程拆页、网页上传接口、对外接口、契约），以及对应的后端测试。** 第 4 节（前端）和第 6 节（打包）留给下一轮，本轮不碰 `web/`、`deploy/`、`build-portable.ps1`。

## 注意

- 上一轮因为网络断线超时，还写坏了中文。这一轮必须做到：
  - 小步提交到磁盘，每完成一节就更新进度文件（UTF-8，用 Python 写），写完自检没有 `???`。
  - 用 apply_patch 改文件；不要把 Python 脚本塞进 apply_patch。
- 界面和错误信息用中文。
- 完成定义沿用 T31-server-pdf.md 中后端相关的条目：`python -m unittest discover -s server/tests` 全部通过，300 页实测数字写进结果。MySQL 连不上时写明交 Claude 运行。
- 结果写到 `--out` 指定的文件，格式同 T31-server-pdf.md「产出与回话」。
- 文件归属、边界同 T31-server-pdf.md。不提交、不推送、不访问外网、不用 pip 安装。
