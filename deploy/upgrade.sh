#!/usr/bin/env bash
set -Eeuo pipefail
SOURCE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=deploy/common.sh
source "$SOURCE/deploy/common.sh"
if [[ ${1:-} == --dry-run ]]; then
    echo 'DRY-RUN：校验新包 → 在线备份 → 暂存新程序 → 停服务 → 替换程序 → 启动迁移 → check；失败回滚旧程序。'
    exit 0
fi
[[ $# == 0 ]] || die '用法：从解压的新包执行 sudo bash deploy/upgrade.sh [--dry-run]'
need_root
choose_python
validate_source
[[ -x "$APP/.python" && -f "$CONF" ]] || die '尚未安装，请先执行 install.sh。'
STAMP=$(date +%Y%m%d-%H%M%S)-$$
OLD=/opt/ocr-workbench.previous-$STAMP
STAGE=/opt/ocr-workbench.next-$STAMP
manage backup
copy_program "$STAGE"
STOPPED=0
MOVED=0
rollback() {
    local code=$?
    ((code != 0)) || code=1
    trap - ERR INT TERM
    set +e
    if ((STOPPED)); then
        systemctl stop "$SERVICE"
        if ((MOVED)); then
            if [[ -d "$APP" ]]; then mv -- "$APP" "/opt/ocr-workbench.failed-$STAMP"; fi
            mv -- "$OLD" "$APP"
        fi
        install_service
        systemctl start "$SERVICE"
        echo '升级失败，已尝试恢复旧程序。数据库可能已经迁移，旧程序若不能启动，请停止服务并按手册从升级前备份恢复数据。' >&2
        systemctl is-active "$SERVICE" >&2
    fi
    echo "保留目录：$STAGE、$OLD；请查看 journalctl -u ocr-workbench。" >&2
    exit "${code:-1}"
}
trap rollback ERR INT TERM
STOPPED=1
systemctl stop "$SERVICE"
mv -- "$APP" "$OLD"
MOVED=1
mv -- "$STAGE" "$APP"
install_service
systemctl start "$SERVICE"
check_ready
trap - ERR INT TERM
echo "升级通过；旧程序保留在 $OLD，配置和数据未替换。请完成登录、页图识别及导出演练后再按保留制度清理旧目录。"
