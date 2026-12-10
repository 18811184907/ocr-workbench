# T22 续做

继续完成 `qa/dispatch/T22-grounding-regions.md` 的全部目标与完成定义，先读该文件及 `qa/dispatch/T22-grounding-regions.progress.md`、`qa/dispatch/T22-grounding-regions.result.md` 了解进度。

追加授权可改（仅限 T22 所需）：
- `server/documents.py`：PageDetail.regions 及返回条件。
- `server/manage.py`：schema 新版本的恢复、迁移和检查。
- `web/tests/core.test.cjs`、`web/tests/management.test.cjs`、`web/tests/workspace.test.cjs`：更新与 T22 冲突的旧断言，不得删减与 T22 无关的断言。

完成后 SQLite 全量后端测试、`node web/tests/verify.cjs`、全部 `web/tests/*.test.cjs` 必须通过。MySQL 和浏览器走查连不上就写明，交 Claude 运行。进度继续写同一个 progress 文件，结果覆盖写到 `--out`。不提交、不推送。
