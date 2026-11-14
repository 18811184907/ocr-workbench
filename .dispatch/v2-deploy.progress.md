# V2 部署执行进度

## 第 1–3 步
- 已核 AGENTS、v2 约定、现有打包脚本与配置示例。
- 打包行为测试先运行失败：package.py 尚不存在；随后实现共享打包器与双平台入口。
- 裁决：使用标准库打包器统一归档权限与 LF；理由：Windows 原生复制不能可靠保留 Linux 执行位；错了代价：打包机需 Python 3.9+。
- 约定问题：示例 timeout_seconds/upstream_retries 与 v2 timeout/retries 命名不一致，保留示例并在手册提示后端确认。

## 第 4–6 步
- 已实现安装、服务、包校验、升级回滚、卸载、定时备份和 nginx 示例。
- 裁决：升级失败自动回滚程序，不自动覆盖数据库；理由：约定仅保证正向迁移，恢复会替换现有数据；错了代价：若迁移不向后兼容，需要停机按备份恢复。
- 裁决：代理覆盖客户端 X-Forwarded-For；理由：约定取首个地址，直接追加会信任伪造 IP；错了代价：多层代理需由网络管理员调整可信链。
- 当前仅作者自审，未使用独立审查。

## 第 7–9 步
- 运维手册完成；formal 检查 error 0 / warn 22，警告主要为运维指令语气与技术用语，按手册读者保留。
- 2 项本地测试通过：归档内容、LF/执行位、有效包校验、篡改拒绝、不存在运行时拒绝。
- 全部 shell 语法与三项 dry-run 通过；本机未安装 shellcheck，未作该检查。PowerShell 入口已实际生成 tar.gz。
- 裁决：不修改禁碰的 .codex 配置；理由：文件归属只授权部署材料；错了代价：portable verify 因项目缺少配置而未通过，项目根验证配置由合流方补齐。

## 第 10–12 步
- 后端执行者已新增 manage.py；只读核对确认子命令、--config 与 --password-stdin 调用匹配。
- 当前后端实现支持 timeout/retries 别名；示例新增上传限制，手册已据实际源码补齐，初始命名差异已有兼容实现。
- 部署测试增至 4 项通过，含可选运行时打包与无权限 dry-run、错误参数拒绝。
- 全项目后端运行 47 项，12 项 error（ThreadingHTTPServer 缺 security）；前端 verify 失败（OCRWorkbench 未定义）。相关文件归其他执行者，未修改。并行合流期间结果仅代表本次运行时状态。
- 未执行浏览器逐项检查：本任务未改界面，当前前后端验证尚失败；Linux root 实装与真实模型联调未执行。

## 最终核验
- Windows PowerShell 已生成 dist/ocr-workbench-2.0.0-linux.tar.gz；归档清单见 deploy/package-files.txt，共 60 个文件。
- 归档无 tests、config.json、data、__pycache__；所有 shell 为 LF 并有执行位。可选 Python 目录已用虚构运行时验证打包，真实独立 Python 未取得、未联网下载。
- UTF-8 与中文损坏检查通过，PowerShell UTF-8 BOM 通过。手册 formal error 0 / warn 22，进度文件 error 0 / warn 3。
- 裁决：显式设置程序目录 0755 和程序文件可读；理由：避免 root 使用 umask 077 导致 ocr 无法加载程序；错了代价：程序源码可被本机用户读取，密钥仍仅在 0640 配置内。

## 续做第 10—12 步
- 已核上次进度、git status/diff、接口约定修订 1；保留既有部署材料，未修改其他执行者文件。
- 新测试先失败（--arch 未识别），实现后 6 项测试通过；新增 tar.gz 输入、架构 ELF 校验、归档路径与链接检查。
- 两份已校验独立 Python 均可读取；准备通过 PowerShell 实际构建双架构包。
- 裁决：架构参数默认 x86_64，所有默认产物带架构后缀；理由：避免双架构包互相覆盖，符合续做要求；错了代价：沿用旧文件名的运维命令需要更新。
- 裁决：升级与回滚同步重装对应 systemd 单元；理由：程序版本可能携带加固配置更新；错了代价：本机直接修改 unit 会被覆盖，应使用 systemd drop-in。

## 并发交回
- 最后检查检测到另一执行流程正在改写本任务文件并构建真实独立 Python 包；不再继续修改共享实现。
- 本轮部署测试最终 6 项通过；bash 语法、中文损坏、BOM、手册 error 0 通过。
- 最终压缩包仍在被写入；package-files.txt 是构建期间快照，不作为最终完整清单。合流方需构建结束后重新生成清单并校验必需文件。
- 裁决：停止并发写入，由当前构建执行方统一包名及最终归档；理由：避免覆盖真实运行时和不同架构构建；错了代价：本轮不能声明最终部署包验收完成。

## 续做第 13—15 步
- shell 语法、安装/升级/卸载 dry-run 通过；shellcheck 未安装。
- portable-tools/checks.py verify 使用临时配置运行本归属全部 6 项部署测试通过；未写项目根 .codex，未冒充前后端全量验证。
- README formal 检查 error 0 / warn 22 / info 2；运维命令和权限要求相关警告保留。UTF-8、中文三问号自检与 PowerShell BOM 通过。
- 首轮双架构构建暴露输出名仍为旧名，已修正并重新串行构建，不将首轮产物作为交付证据。

## 续做第 16—18 步
- 首个真实 x86_64 包逐项检查发现独立 Python 内置 itclConfig.sh 缺少执行位；该问题来自运行时组件，但按全部 .sh 的验收范围补测。
- 补测实际失败（运行时 shell 执行位为零），随后统一处理归档输入内 shell 的 LF 与 0755；双架构重新构建后再验收。
- 裁决：运行时内置 shell 也统一 LF 与执行位；理由：完成定义要求包内全部 .sh，不能只检查 deploy；错了代价：与运行时发布原包的单文件摘要不同，完整来源包摘要仍应单独保留。

## 续做第 19—21 步
- x86_64 最终包通过流式逐项检查：4631 项，普通文件 SHA-256 与 manifest 完全一致，全部 shell 为 LF 且有执行位，运行时 ELF 为 x86_64，无 tests/config.json/data/__pycache__。
- SHA-256：09d394cabb4ce7e1c52b89f3abe8fc00bd95873233523f9d0c722163e9062891。
- Bash 入口使用本地虚构 aarch64 目录运行时成功打包；PowerShell 真实双架构包串行构建中，aarch64 等待最终检查。
- 更新后的全部 6 项部署测试再次经 portable verify 通过；本任务仅验证部署归属，不替代前后端执行者的完整检查。

## 续做最终核验（第 22—24 步）
- PowerShell 入口最终双架构包均已生成，各 4631 项；逐项摘要与 manifest 一致，无 tests/config.json/data/__pycache__，全部 .sh 为 LF 且有执行位，ELF 架构分别为 62/183。完整清单见 deploy/package-files.txt。
- aarch64 SHA-256：8e7462ba615b1ca9da94e8c6e2385f67696b2020347e1f7e9832a14824b85a4a；x86_64 摘要见上一节。仅这两个带架构后缀的最终包作为本轮交付，旧无后缀包不作为交付依据。
- 全部 shell 的 bash -n、PowerShell 语法、三项 dry-run、6 项部署测试及 portable verify 通过；UTF-8、中文三问号自检、PowerShell BOM 通过。手册 formal error 0 / warn 22；打包器 formal error 0 / warn 4，警告按操作提示语境保留。
- 接口约定修订 1 已读，对部署子命令无影响；timeout/retries 别名与现有示例主键差异已在手册逐项说明。未实现或修改 manage.py，未改归属外源文件。
- 遗留：shellcheck 未安装；未执行 root 实装、Linux 运行时启动、各发行版兼容性、真实模型与备份恢复演练。前后端仍在并行合流，发布包应由合流方在最终代码冻结后重新生成。作者自行审查，未作独立审查。
