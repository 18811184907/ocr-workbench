#!/usr/bin/env bash
set -euo pipefail
ROOT=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
for py in python3.12 python3.11 python3.10 python3.9 python3.8 python3 python; do
    if command -v "$py" >/dev/null && "$py" -c 'import sys; sys.exit(sys.version_info < (3,9))'; then
        exec "$py" "$ROOT/deploy/package.py" "$@"
    fi
done
echo '打包机需要 Python 3.9+；目标服务器仍支持 Python 3.8。' >&2
exit 1
