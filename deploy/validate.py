"""Validate the extracted program manifest, never fetch network resources."""
import hashlib
import json
import pathlib
import sys

root = pathlib.Path(sys.argv[1]).resolve()
manifest = root / 'deploy/manifest.json'
if not manifest.is_file():
    sys.exit('缺少 deploy/manifest.json；必须使用 build-linux 生成的完整包')
entries = json.loads(manifest.read_text(encoding='utf-8'))
for required in ('server/app.py', 'web/index.html', 'VERSION', 'config.example.json', 'deploy/install.sh', 'deploy/common.sh', 'deploy/validate.py', 'deploy/ocr-workbench.service'):
    if required not in entries:
        sys.exit('包清单缺少：' + required)
for path in root.rglob('*'):
    if path.is_symlink():
        if 'runtime/python/' not in path.relative_to(root).as_posix() or root not in path.resolve().parents:
            sys.exit('包内符号链接越界：' + str(path))
    elif path.is_file() and path != manifest and path.relative_to(root).as_posix() not in entries:
        sys.exit('包内出现未登记文件：' + str(path))
for name, expected in entries.items():
    path = root / name
    if path.is_symlink() or root not in path.resolve().parents or not path.is_file():
        sys.exit('包内路径无效：' + name)
    if hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        sys.exit('包内文件校验失败：' + name)
print('程序包校验通过（完整性校验不替代可信渠道来源校验）')
