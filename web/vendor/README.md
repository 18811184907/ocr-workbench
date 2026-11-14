# 第三方前端库（离线内置，勿改）

| 目录 | 来源 | 版本 | 许可 | 用途 |
| --- | --- | --- | --- | --- |
| pdfjs | pdfjs-dist（legacy build） | 3.11.174 | Apache-2.0 | PDF 逐页渲染 |
| tabler | @tabler/core dist/css/tabler.min.css | 1.7.1 | MIT（https://github.com/tabler/tabler/blob/master/LICENSE） | 界面组件与主题 |
| tabler-icons | @tabler/icons-webfont | 3.49.0 | MIT | 图标字体，类名 `ti ti-<名称>` |
| marked | marked lib/marked.umd.js | 18.1.1 | MIT | 渲染模型输出的 Markdown 与表格，全局 `marked` |
| dompurify | dompurify dist/purify.min.js | 3.4.17 | MPL-2.0 或 Apache-2.0 | 净化 marked 输出的 HTML，全局 `DOMPurify` |
| sortable | sortablejs（随 tabler 分发） | 见文件头 | MIT | 材料内页序拖动 |

仅使用 CSS 与上述脚本，不使用 tabler 的 JS。所有文件从 npm 官方包取得，未修改。
