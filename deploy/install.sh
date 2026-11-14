#!/usr/bin/env bash
set -euo pipefail
SOURCE=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
# shellcheck source=deploy/common.sh
source "$SOURCE/deploy/common.sh"
NONINTERACTIVE=0
DRY=0
PASSWORD_FILE=''
API_KEY_FILE=''
BEHIND_PROXY=0
ADMIN=${OCR_ADMIN_USERNAME:-admin}
API_URL=${OCR_API_URL:-}
MODEL=${OCR_MODEL:-}
API_KEY=${OCR_API_KEY:-}
HOST=${OCR_HOST:-127.0.0.1}
PORT=${OCR_PORT:-8765}
while (($#)); do
    case "$1" in
        --dry-run) DRY=1; shift ;;
        --non-interactive) NONINTERACTIVE=1; shift ;;
        --behind-proxy) BEHIND_PROXY=1; shift ;;
        --admin-password-file|--admin-username|--api-url|--model|--api-key-file|--host|--port)
            (($# >= 2)) || die "参数 $1 缺少值"
            case "$1" in
                --admin-password-file) PASSWORD_FILE=$2 ;;
                --admin-username) ADMIN=$2 ;;
                --api-url) API_URL=$2 ;;
                --model) MODEL=$2 ;;
                --api-key-file) API_KEY_FILE=$2 ;;
                --host) HOST=$2 ;;
                --port) PORT=$2 ;;
            esac
            shift 2 ;;
        *) die "未知参数：$1" ;;
    esac
done
if ((DRY)); then
    printf '%s\n' 'DRY-RUN：不读取密码、不写文件、不执行安装。' \
        '检查 Python/SQLite、架构、包清单和 systemd；创建 ocr 系统用户。' \
        '程序写入 /opt/ocr-workbench；首次生成 /etc/ocr-workbench/config.json。' \
        '数据目录 /var/lib/ocr-workbench；已有配置和管理员保留。' \
        '执行 manage.py init；安装并启用 systemd；执行 manage.py check。'
    exit 0
fi
[[ -z "$PASSWORD_FILE" ]] || validate_secret_file "$PASSWORD_FILE"
[[ -z "$API_KEY_FILE" ]] || validate_secret_file "$API_KEY_FILE"
need_root
[[ $(uname -m) == x86_64 || $(uname -m) == aarch64 ]] || die '仅支持 x86_64/aarch64 Linux。'
command -v systemctl >/dev/null || die '需要 systemd 服务管理器。'
command -v runuser >/dev/null || die '缺少 runuser，请离线安装 util-linux。'
choose_python
validate_source
enable_proxy() {
    ((BEHIND_PROXY)) || return 0
    "$PYTHON" - "$CONF" <<'PY'
import json, os, sys, tempfile
path = sys.argv[1]
with open(path, encoding='utf-8') as source:
    config = json.load(source)
config.update(cookie_secure=True, trusted_proxy=True)
descriptor, temporary = tempfile.mkstemp(prefix='.proxy-', dir=os.path.dirname(path))
try:
    with os.fdopen(descriptor, 'w', encoding='utf-8') as destination:
        json.dump(config, destination, ensure_ascii=False, indent=2)
    os.replace(temporary, path)
finally:
    if os.path.exists(temporary):
        os.unlink(temporary)
PY
    chown root:ocr "$CONF"
    chmod 0640 "$CONF"
}
if [[ -d "$APP" ]]; then
    [[ -x "$APP/.python" && -f "$CONF" ]] || die '发现不完整安装，请检查目录后处理，禁止直接覆盖。'
    echo '已有安装：保留程序、配置与管理员；版本替换请使用 upgrade.sh。'
    enable_proxy
    if [[ -n "$PASSWORD_FILE" ]]; then
        [[ -f "$PASSWORD_FILE" && ! -L "$PASSWORD_FILE" ]] || die '管理员密码文件必须是普通文件。'
        manage init --admin-username "$ADMIN" --password-stdin < "$PASSWORD_FILE"
    elif ((NONINTERACTIVE)); then
        manage init --admin-username "$ADMIN" --password-stdin < /dev/null
    elif [[ -f "$DATA/ocr.db" ]]; then
        manage init
    else
        die '先前初始化未完成，请带 --admin-password-file 再次执行。'
    fi
    install_service
    systemctl enable --now "$SERVICE"
    check_ready
    exit 0
fi
if ! id ocr >/dev/null 2>&1; then
    NOLOGIN=$(command -v nologin || true)
    [[ -n "$NOLOGIN" ]] || NOLOGIN=/sbin/nologin
    useradd --system --user-group --home-dir "$DATA" --no-create-home --shell "$NOLOGIN" ocr
else
    [[ $(id -u ocr) != 0 ]] || die 'ocr 用户不能是 root。'
    [[ $(getent passwd ocr | cut -d: -f7) == */nologin ]] || die '现有 ocr 用户必须使用 nologin shell。'
fi
install -d -m 0750 -o root -g ocr /etc/ocr-workbench
install -d -m 0750 -o ocr -g ocr "$DATA"
if [[ ! -f "$CONF" ]]; then
    if (( ! NONINTERACTIVE )); then
        DEFAULT_URL=$("$PYTHON" -c 'import json,sys; print(json.load(open(sys.argv[1]))["api_url"])' "$SOURCE/config.example.json")
        DEFAULT_MODEL=$("$PYTHON" -c 'import json,sys; print(json.load(open(sys.argv[1]))["model"])' "$SOURCE/config.example.json")
        read -r -p "模型地址 [$DEFAULT_URL]：" API_URL
        API_URL=${API_URL:-$DEFAULT_URL}
        read -r -p "模型名称 [$DEFAULT_MODEL]：" MODEL
        MODEL=${MODEL:-$DEFAULT_MODEL}
        if [[ -z "$API_KEY_FILE" ]]; then
            read -r -s -p 'API Key（可留空）：' API_KEY; echo
        fi
        echo '无 nginx 且需其他电脑访问时可填 0.0.0.0；请限制防火墙来源。'
        read -r -p "监听地址 [$HOST]：" INPUT; HOST=${INPUT:-$HOST}
        read -r -p "监听端口 [$PORT]：" INPUT; PORT=${INPUT:-$PORT}
    fi
    if [[ -n "$API_KEY_FILE" ]]; then
        IFS= read -r API_KEY < "$API_KEY_FILE" || true
    fi
    export API_URL MODEL API_KEY HOST PORT BEHIND_PROXY
    "$PYTHON" - "$SOURCE/config.example.json" "$CONF" <<'PY'
import json, os, sys
config = json.load(open(sys.argv[1], encoding='utf-8'))
for key in ('api_url', 'model', 'api_key', 'host'):
    value = os.environ[key.upper()]
    if value or key == 'api_key':
        config[key] = value
port = int(os.environ['PORT'])
if not 1 <= port <= 65535:
    sys.exit('端口必须为 1–65535')
behind_proxy = os.environ['BEHIND_PROXY'] == '1'
config.update(port=port, data_dir='/var/lib/ocr-workbench', cookie_secure=behind_proxy, trusted_proxy=behind_proxy, mock=False)
fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o640)
with os.fdopen(fd, 'w', encoding='utf-8') as stream:
    json.dump(config, stream, ensure_ascii=False, indent=2)
PY
    unset API_KEY
fi
chown root:ocr "$CONF"
chmod 0640 "$CONF"
enable_proxy
if [[ ! -f "$DATA/ocr.db" ]]; then
    if [[ -n "$PASSWORD_FILE" ]]; then
        [[ -f "$PASSWORD_FILE" && ! -L "$PASSWORD_FILE" ]] || die '管理员密码文件必须是普通文件。'
    elif ((NONINTERACTIVE)); then
        die '首次非交互安装必须提供 --admin-password-file；密码不接受命令行明文。'
    else
        read -r -s -p '首个管理员密码：' PASSWORD; echo
        read -r -s -p '再次输入密码：' CONFIRM; echo
        [[ "$PASSWORD" == "$CONFIRM" ]] || die '两次密码不一致。'
    fi
fi
copy_program "$APP"
if [[ -n "$PASSWORD_FILE" ]]; then
    manage init --admin-username "$ADMIN" --password-stdin < "$PASSWORD_FILE"
elif [[ -n ${PASSWORD:-} ]]; then
    printf '%s\n' "$PASSWORD" | manage init --admin-username "$ADMIN" --password-stdin
    unset PASSWORD CONFIRM
else
    if ((NONINTERACTIVE)); then
        manage init --admin-username "$ADMIN" --password-stdin < /dev/null
    else
        manage init
    fi
fi
install_service
systemctl enable --now "$SERVICE"
check_ready || die '服务检查失败，请查看 journalctl -u ocr-workbench；配置数据已保留。'
echo "安装完成：访问 http://$HOST:$PORT/（0.0.0.0 请换成服务器地址）；随后配置 HTTPS、建账号和定时备份，详见 deploy/README.md。"
