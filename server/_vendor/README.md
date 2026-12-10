# 第三方代码

后端约定只用 Python 标准库，本目录是唯一例外。

| 包 | 版本 | 许可证 | 来源 | 用途 |
|---|---|---|---|---|
| PyMySQL | 1.1.2 | MIT（见 `pymysql/LICENSE`） | PyPI `pymysql-1.1.2-py3-none-any.whl`，sha256 `e6b1d89711dd51f8f74b1631fe08f039e7d76cf67a42a323d3178f0f25762ed9` | `db_backend=mysql` 时连接 MySQL；纯 Python，兼容 3.8 |

不要修改本目录内的源码；升级时整体替换并更新上表。
