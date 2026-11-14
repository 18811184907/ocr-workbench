#!/usr/bin/env bash
# Shared fixed deployment paths. Source this file; do not execute it directly.
APP=/opt/ocr-workbench
CONF=/etc/ocr-workbench/config.json
DATA=/var/lib/ocr-workbench
SERVICE=ocr-workbench
die() { echo "错误：$*" >&2; exit 1; }
need_root() { [[ ${EUID:-$(id -u)} -eq 0 ]] || die '请使用 sudo bash 执行；dry-run 无需 root。'; }
choose_python() {
    local candidate
    for candidate in python3.12 python3.11 python3.10 python3.9 python3.8 python3 "$SOURCE/runtime/python/bin/python3"; do
        if command -v "$candidate" >/dev/null 2>&1 && "$candidate" -c 'import sys,sqlite3; sys.exit(sys.version_info < (3,8) or sqlite3.sqlite_version_info < (3,8))' 2>/dev/null; then
            PYTHON=$(command -v "$candidate")
            return
        fi
    done
    die '未找到 Python ≥3.8 且含 SQLite ≥3.8 的运行时。请离线安装发行版 python38/python3.9 和 sqlite 支持包，或重新打包时用 --with-python 附带同架构独立 Python。'
}
validate_source() {
    [[ -d "$SOURCE" && "$SOURCE" != "$APP" && "$SOURCE" != / ]] || die '请从已解压的新包目录运行，不能使用现有安装目录。'
    local file
    for file in server/app.py server/manage.py web/index.html config.example.json VERSION deploy/ocr-workbench.service; do
        [[ -f "$SOURCE/$file" && ! -L "$SOURCE/$file" ]] || die "新包缺少普通文件：$file（请等待 v2 后端合流后重新打包）"
    done
    "$PYTHON" "$SOURCE/deploy/validate.py" "$SOURCE"
}
copy_program() {
    local target=$1 item
    install -d -m 0755 "$target"
    for item in server web deploy runtime config.example.json README.md VERSION docs; do
        [[ ! -e "$SOURCE/$item" ]] || cp -a -- "$SOURCE/$item" "$target/"
    done
    chown -R root:root "$target"
    chmod -R go-w "$target"
    find "$target" -type d -exec chmod 0755 {} +
    find "$target" -type f -exec chmod a+r {} +
    if [[ "$PYTHON" == "$SOURCE/runtime/"* ]]; then
        ln -sfn "$APP/runtime/python/bin/python3" "$target/.python"
    else
        ln -sfn "$PYTHON" "$target/.python"
    fi
}
manage() { runuser -u ocr -- "$APP/.python" "$APP/server/manage.py" "$@" --config "$CONF"; }
install_service() {
    local version
    version=$(systemctl --version | head -n 1 | awk '{print $2}')
    # systemd 219: ProtectSystem=strict (232) and kernel tunables (232) unavailable.
    if [[ "$version" =~ ^[0-9]+$ ]] && (( version < 232 )); then
        sed -e 's/ProtectSystem=strict/ProtectSystem=full/' -e '/^ProtectKernelTunables=/d' -e 's/^ReadWritePaths=/ReadWriteDirectories=/' "$APP/deploy/ocr-workbench.service" > /etc/systemd/system/ocr-workbench.service
    else
        cp "$APP/deploy/ocr-workbench.service" /etc/systemd/system/ocr-workbench.service
    fi
    systemctl daemon-reload
}
check_ready() {
    local attempt
    for attempt in {1..15}; do
        if systemctl is-active --quiet "$SERVICE" && manage check; then return; fi
        sleep 2
    done
    return 1
}
