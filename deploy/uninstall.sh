#!/usr/bin/env bash
set -euo pipefail
SOURCE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=deploy/common.sh
source "$SOURCE/deploy/common.sh"
PURGE=0
case "${1:-}" in
    --dry-run) echo 'DRY-RUN：停用服务、删除固定程序目录；默认保留配置数据，--purge 需要两次确认。'; exit 0 ;;
    --purge) PURGE=1 ;;
    '') ;;
    *) die '用法：uninstall.sh [--purge|--dry-run]' ;;
esac
[[ $# -le 1 ]] || die '参数过多'
need_root
read -r -p '将停止服务并删除 /opt/ocr-workbench；输入 UNINSTALL 确认：' ANSWER
[[ "$ANSWER" == UNINSTALL ]] || die '已取消'
if ((PURGE)); then
    echo '将永久删除配置、数据库、原件和本机备份。请先核实异机备份。'
    read -r -p '输入 PURGE 确认删除全部数据：' ANSWER
    [[ "$ANSWER" == PURGE ]] || die '已取消，未删除任何文件'
fi
systemctl disable --now "$SERVICE"
rm -f -- /etc/systemd/system/ocr-workbench.service
systemctl daemon-reload
[[ ! -L "$APP" ]] || die '程序目录为符号链接，拒绝删除'
rm -rf -- /opt/ocr-workbench
if ((PURGE)); then
    [[ ! -L /etc/ocr-workbench && ! -L "$DATA" ]] || die '配置或数据目录为符号链接，拒绝删除'
    rm -rf -- /etc/ocr-workbench /var/lib/ocr-workbench
fi
echo '卸载完成。ocr 用户、定时任务和 previous/failed 目录保留，请按手册核查。'
