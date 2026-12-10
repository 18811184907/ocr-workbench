# 派发 T1：后端按契约修订 8 改造

仓库：`e:\大模型\OCR\ocr-app`，分支 `feat/prototype-system`（已切好，不要切换分支、不要提交）。先读 `AGENTS.md`、`docs/plans/2026-11-18-prototype-system.md`、`docs/CONTRACT-v2.md` 第 7 节「修订 8」。

## 目标

后端实现契约修订 8 的全部条目，并把旧测试中与修订 8 冲突的断言改正：

1. 收藏：`favorites` 表，`schema_version` 1→2 自动迁移（事务内；v1 库能升级，v2 库重复启动不报错；版本高于 2 仍报错）。`PUT /documents/{id}/favorite`，审计 `favorite`。
2. DocumentSummary 增加 `favorite`、`kind`；`recognition` 增加 `waiting`。`history()` 里的 SQL 聚合与 `summary()` 的计算必须一致（抽一个共用函数或常量，不要两处各写一遍）。
3. `GET /documents` 新参数 `mine`、`favorite`、`kind`、`order`，`recognition=waiting`；非法值 400。
4. `editable` 不再依赖作业状态（`documents.py` 两处）。检查所有用到 `batch_status == 'open'` 做权限判断的地方，一并改。
5. 配额改为每人每日（`documents.py` 约 109 行），设置项标签改名（`runtime_settings.py`）。
6. 单页重试放宽到无人工修改的 `done` 页；新增 `POST /documents/{id}/recognize`（整体原子：校验全部通过才入队）；新错误码 `MANUAL_EDIT`、`BUSY_DOCUMENT`；重新识别时已核对材料退回 pending 并记 `review_reset`；审计 `recognize_request`。新路由加进 `api.py` 的 ROUTES。
7. 默认值：`max_file_bytes` 30 MB、`max_pages` 30（`config.py` DEFAULTS；`config.example.json` 若写了这两项也同步）。

## 完成定义

- `python -m unittest discover -s server/tests` 全部通过。
- 新增测试文件 `server/tests/test_revision8.py`，每条至少一个正例一个反例，含：v1→v2 迁移（用旧 SCHEMA 建库后启动）、管理员收藏他人材料不影响所有人、`recognize` 有人工修改时整体不变、重新识别重置核对、按日配额跨日不累计（可注入日期或改 created_at）、`order=asc`、`recognition=waiting`。
- 兼容 Python 3.8：不用 3.9+ 语法（如 `dict | dict`、`str.removeprefix`、内置泛型 `list[int]` 注解）。
- 不改 `web/**`。

## 产出与回话格式

- 每完成 3 步写一次 `qa/dispatch/T1-backend.progress.md`。
- 自己做的取舍写成「裁决：决定；理由；错了代价」，记在 progress 文件里。
- 最后回话只写：结论（通过的测试数）、改动文件清单（文件:行号范围）、裁决列表、发现的契约问题。不要贴源码。

## 文件归属

- 可改：`server/**`、`config.example.json`、`qa/dispatch/T1-backend.progress.md`。
- 禁碰：`web/**`、`docs/**`、`AGENTS.md`、`README.md`、`design/**`、`dist/**`、`data/**`。若发现契约有错或缺口，写进回话，不要改契约文件。

## 边界

- 只用标准库。不调用任何真实模型地址；测试用模拟模式或桩。
- 不删除旧接口（结束作业、局部识别、页序、字段、取消）。
- 不做 git 提交。
