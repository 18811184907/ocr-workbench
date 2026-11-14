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
validate_secret_file() {
    local path=$1 mode
    [[ -f "$path" && ! -L "$path" ]] || die '凭据文件必须是普通文件，不能是链接。'
    mode=$(stat -c '%a' -- "$path") || die '无法检查凭据文件权限。'
    [[ "$mode" =~ ^[0-7]{3,4}$ ]] || die '凭据文件权限无效。'
    (( (8#$mode & 077) == 0 )) || die '凭据文件不能被其他用户读取，请先 chmod 600。'
}
update_install_config() {
    local path=$1 key_file=$2 behind_proxy=$3
    [[ -n "$key_file" || "$behind_proxy" == 1 ]] || return 0
    "$PYTHON" - "$path" "$key_file" "$behind_proxy" <<'PY' || return $?
import ipaddress, json, os, sys, tempfile
path, key_file, behind_proxy = sys.argv[1:]
with open(path, encoding='utf-8') as source:
    config = json.load(source)
if key_file:
    with open(key_file, encoding='utf-8-sig') as source:
        config['api_key'] = source.readline().rstrip('\r\n')
if behind_proxy == '1':
    config.update(cookie_secure=True, trusted_proxy=True)
if config.get('trusted_proxy'):
    host = config.get('host', '127.0.0.1')
    try:
        loopback = ipaddress.ip_address(host).is_loopback
    except ValueError:
        loopback = host.lower() == 'localhost'
    if not loopback:
        sys.exit('trusted_proxy=true requires a loopback host')
descriptor, temporary = tempfile.mkstemp(prefix='.config-', dir=os.path.dirname(path))
try:
    with os.fdopen(descriptor, 'w', encoding='utf-8') as destination:
        json.dump(config, destination, ensure_ascii=False, indent=2)
        destination.flush()
        os.fsync(destination.fileno())
    os.replace(temporary, path)
finally:
    if os.path.exists(temporary):
        os.unlink(temporary)
PY
    chown root:ocr "$path"
    chmod 0640 "$path"
}
render_service() {
    local version=$1 unit=$2
    [[ "$version" =~ ^[0-9]+$ ]] || die '无法识别 systemd 版本。'
    awk -v version="$version" '
        version < 232 && /^ProtectSystem=strict$/ { print "ProtectSystem=full"; next }
        version < 232 && /^ReadWritePaths=/ { sub(/^ReadWritePaths=/,"ReadWriteDirectories=") }
        version < 232 && /^(ProtectKernelTunables|RestrictNamespaces|SystemCallFilter)=/ { next }
        version < 231 && /^ProtectKernelModules=/ { next }
        version < 235 && /^LockPersonality=/ { next }
        { print }
    ' "$unit"
}
install_service() {
    local version
    version=$(systemctl --version | head -n 1 | awk '{print $2}')
    render_service "$version" "$APP/deploy/ocr-workbench.service" > /etc/systemd/system/ocr-workbench.service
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
if [[ "${BASH_SOURCE[0]}" == "$0" && ${1:-} == --dry-run ]]; then
    printf '%s\n' 'DRY-RUN：共享部署函数已加载，不执行安装。'
fi
