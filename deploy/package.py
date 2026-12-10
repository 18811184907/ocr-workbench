"""Build an offline Linux archive using only the Python standard library."""
import argparse
import io
import hashlib
import json
import pathlib
import tarfile
import posixpath
import zipfile


def verify_arch(data, arch):
    machine = {'x86_64': 62, 'aarch64': 183}[arch]
    if len(data) < 20 or data[:6] != b'\x7fELF\x02\x01' or int.from_bytes(data[18:20], 'little') != machine:
        raise ValueError('独立 Python 必须为匹配 --arch 的 64 位 Linux ELF 程序')


WHEEL_PYTHON = 'cp312'  # 便携 Linux 包内置的 python-build-standalone 版本


def wheel_members(directory, arch):
    """Yield (TarInfo, data) for lib/ from the optional PDF wheels; validate tags and paths first."""
    wheels = sorted(pathlib.Path(directory).glob('*.whl'))
    if not wheels:
        raise ValueError('--with-wheels 目录中没有 .whl 文件')
    seen = {}
    for wheel in wheels:
        parts = wheel.name[:-4].split('-')
        if len(parts) not in (5, 6):
            raise ValueError('无法识别的 wheel 文件名: ' + wheel.name)
        python_tags, abi_tags, platform_tags = (set(x.split('.')) for x in parts[-3:])
        if not python_tags & {WHEEL_PYTHON, 'py3'} or not abi_tags & {WHEEL_PYTHON, 'abi3', 'none'}:
            raise ValueError('wheel 与内置 Python 3.12 不匹配: ' + wheel.name)
        if not any(tag.endswith('_' + arch) and 'linux' in tag for tag in platform_tags):
            raise ValueError('wheel 与 --arch ' + arch + ' 不匹配: ' + wheel.name)
        with zipfile.ZipFile(str(wheel)) as archive:
            for item in archive.infolist():
                path = pathlib.PurePosixPath(item.filename)
                if item.is_dir():
                    continue
                if path.is_absolute() or '..' in path.parts or '\\' in item.filename or ':' in item.filename:
                    raise ValueError('wheel 路径越界: ' + item.filename)
                if '__pycache__' in path.parts or path.suffix == '.pyc':
                    continue
                name = 'lib/' + path.as_posix()
                if name in seen:
                    raise ValueError('wheel 之间文件重复: ' + item.filename)
                seen[name] = wheel.name
                data = archive.read(item)
                info = tarfile.TarInfo(name)
                info.size, info.mode = len(data), 0o644
                yield info, data


def runtime_members(source, arch):
    """Validate before writing; never extract untrusted archive paths."""
    with tarfile.open(str(source), 'r:gz') as archive:
        members = archive.getmembers()
        names = {m.name: m for m in members}
        if len(names) != len(members):
            raise ValueError('运行时归档含重复路径')
        for member in members:
            path = pathlib.PurePosixPath(member.name)
            if path.is_absolute() or '..' in path.parts or not path.parts or path.parts[0] != 'python' or '\\' in member.name:
                raise ValueError('运行时归档路径越界: ' + member.name)
            if not (member.isfile() or member.isdir() or member.issym()):
                raise ValueError('运行时归档含不支持的文件类型: ' + member.name)
            for parent in path.parents:
                if parent.as_posix() in names and names[parent.as_posix()].issym():
                    raise ValueError('运行时归档文件位于符号链接下: ' + member.name)
            if member.issym():
                target = posixpath.normpath(posixpath.join(posixpath.dirname(member.name), member.linkname))
                if member.linkname.startswith('/') or not target.startswith('python/') or '\\' in member.linkname:
                    raise ValueError('运行时符号链接越界: ' + member.name)
        interpreter = names.get('python/bin/python3')
        visited = set()
        while interpreter is not None and interpreter.issym():
            if interpreter.name in visited:
                raise ValueError('运行时符号链接循环')
            visited.add(interpreter.name)
            interpreter = names.get(posixpath.normpath(posixpath.join(posixpath.dirname(interpreter.name), interpreter.linkname)))
        if interpreter is None or not interpreter.isfile():
            raise ValueError('运行时归档缺少 python/bin/python3')
        verify_arch(archive.extractfile(interpreter).read(64), arch)
        for member in members:
            if member.isdir():
                continue
            relative = pathlib.PurePosixPath(member.name).relative_to('python')
            if set(relative.parts) & {'tests', '__pycache__', 'data', 'config.json', '.codex'} or relative.suffix == '.pyc':
                continue
            info = tarfile.TarInfo('runtime/python/' + relative.as_posix())
            info.mode = member.mode & 0o777
            if member.issym():
                info.type, info.linkname = tarfile.SYMTYPE, member.linkname
                yield info, None
            else:
                data = archive.extractfile(member).read()
                if relative.suffix == '.sh':
                    data = data.replace(b'\r\n', b'\n')
                    info.mode = 0o755
                info.size = len(data)
                yield info, data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--with-python', type=pathlib.Path)
    parser.add_argument('--output', type=pathlib.Path)
    parser.add_argument('--arch', choices=('x86_64', 'aarch64'), default='x86_64')
    parser.add_argument('--with-wheels', type=pathlib.Path,
                        help='含 pypdfium2/Pillow wheel 的目录，解压到 lib/ 以启用服务器拆分 PDF')
    parser.add_argument('--dry-run', action='store_true')
    args = parser.parse_args()
    root = pathlib.Path(__file__).resolve().parents[1]
    version = (root / 'VERSION').read_text(encoding='utf-8').strip()
    if not version or any(c not in '0123456789.-abcdefghijklmnopqrstuvwxyz' for c in version):
        parser.error('VERSION 格式无效')
    runtime = args.with_python
    runtime_archive = runtime if runtime and runtime.is_file() else None
    if runtime_archive:
        # Consume once to reject unsafe input before creating the output.
        for _ in runtime_members(runtime_archive, args.arch):
            pass
    elif runtime:
        if (runtime / 'python/bin/python3').is_file():
            runtime = runtime / 'python'
        if not (runtime / 'bin/python3').is_file():
            parser.error('--with-python 需要 install_only 目录或 tar.gz，内含 bin/python3')
        verify_arch((runtime / 'bin/python3').read_bytes()[:64], args.arch)
    wheel_count = 0
    if args.with_wheels:
        try:
            for _ in wheel_members(args.with_wheels, args.arch):
                wheel_count += 1
        except (ValueError, OSError, zipfile.BadZipFile) as exc:
            parser.error(str(exc))
        if not runtime:
            print('提示：未指定 --with-python，PDF 组件为 Python 3.12 编译，只在内置运行时下生效；用系统 Python 时将降级为浏览器拆页。')
    else:
        print('提示：未指定 --with-wheels，安装包不含 PDF 组件，PDF 将由浏览器拆页。')
    output = args.output or root / 'dist' / ('ocr-workbench-' + version + '-linux-' + args.arch + '.tar.gz')
    if runtime_archive and output.resolve() == runtime_archive.resolve():
        parser.error('输出不能覆盖输入运行时')
    if args.dry_run:
        print('DRY-RUN：已验证本地参数，不创建目录或压缩包。目标：' + str(output))
        return
    output.parent.mkdir(parents=True, exist_ok=True)
    sources = [(root / name, name) for name in ('server', 'web', 'deploy', 'config.example.json', 'README.md', 'VERSION')]
    if (root / 'docs/DEPLOY.md').exists():
        sources.append((root / 'docs/DEPLOY.md', 'docs/DEPLOY.md'))
    if runtime and not runtime_archive:
        sources.append((runtime, 'runtime/python'))
    manifest = {}
    with tarfile.open(str(output), 'w:gz', format=tarfile.PAX_FORMAT) as archive:
        if runtime_archive:
            for info, data in runtime_members(runtime_archive, args.arch):
                archive.addfile(info, io.BytesIO(data) if data is not None else None)
                if data is not None:
                    manifest[info.name] = hashlib.sha256(data).hexdigest()
        if args.with_wheels:
            for info, data in wheel_members(args.with_wheels, args.arch):
                archive.addfile(info, io.BytesIO(data))
                manifest[info.name] = hashlib.sha256(data).hexdigest()
        for source, prefix in sources:
            paths = sorted(source.rglob('*')) if source.is_dir() else [source]
            for path in paths:
                relative = path.relative_to(source) if source.is_dir() else pathlib.Path()
                if set(relative.parts) & {'tests', '__pycache__', 'data', 'config.json', '.codex'} or path.name.startswith('test_') or path.suffix == '.pyc' or path.name in ('manifest.json', 'package-files.txt'):
                    continue
                name = (pathlib.PurePosixPath(prefix) / pathlib.PurePosixPath(relative.as_posix())).as_posix()
                if path.is_symlink():
                    resolved = path.resolve()
                    if not resolved.is_relative_to(source.resolve()):
                        raise ValueError('运行时符号链接越界: ' + str(path))
                    info = archive.gettarinfo(str(path), name)
                    archive.addfile(info)
                elif path.is_file():
                    data = path.read_bytes()
                    if path.suffix == '.sh':
                        data = data.replace(b'\r\n', b'\n')
                    info = tarfile.TarInfo(name)
                    info.size = len(data)
                    info.mode = 0o755 if path.suffix == '.sh' or prefix == 'runtime/python' and ('bin' in relative.parts or path.stat().st_mode & 0o111) else 0o644
                    archive.addfile(info, io.BytesIO(data))
                    manifest[name] = hashlib.sha256(data).hexdigest()
        data = json.dumps(manifest, sort_keys=True, indent=2).encode('utf-8')
        info = tarfile.TarInfo('deploy/manifest.json')
        info.mode, info.size = 0o644, len(data)
        archive.addfile(info, io.BytesIO(data))
    print('已生成：' + str(output))


if __name__ == '__main__':
    main()
