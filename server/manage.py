"""Dependency-free administration and backup commands (Python 3.8+)."""
import argparse
from contextlib import ExitStack, closing
from datetime import datetime
import getpass
import json
import locale
import ipaddress
import os
from pathlib import Path, PurePosixPath
import shutil
import socket
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time

if not __package__:
    # Embedded Python's ._pth excludes the script directory by default.
    _HERE = str(Path(__file__).resolve().parent)
    if _HERE not in sys.path:
        sys.path.insert(0, _HERE)
    from audit import write
    from config import DEFAULT_PATH, load_config
    from db import Database, MysqlDialect, SCHEMA_VERSION
    from ocr_client import ServiceError, recognize
    from retention import purge
    from runtime_settings import RuntimeSettings
    from model_probe import probe_model
    from security import Security
    from storage import Storage
    from maintenance import maintenance_lock
else:
    from .audit import write
    from .config import DEFAULT_PATH, load_config
    from .db import Database, MysqlDialect, SCHEMA_VERSION
    from .ocr_client import ServiceError, recognize
    from .retention import purge
    from .runtime_settings import RuntimeSettings
    from .model_probe import probe_model
    from .security import Security
    from .storage import Storage
    from .maintenance import maintenance_lock


TABLES = ('users', 'api_clients', 'api_usage', 'sessions', 'batches', 'documents', 'pages', 'favorites',
          'audit_log', 'settings', 'model_profiles', 'categories', 'category_feedback')


def parser():
    result = argparse.ArgumentParser(description='OCR 系统维护')
    result.add_argument('--config', default=None)
    children = result.add_subparsers(dest='command', required=True)
    for name in ('init', 'create-user', 'reset-password', 'backup', 'restore', 'purge-now', 'check', 'migrate-to-mysql'):
        child = children.add_parser(name)
        child.add_argument('--config', default=argparse.SUPPRESS)
        if name == 'init':
            child.add_argument('--admin-username')
            child.add_argument('--password-stdin', action='store_true')
        elif name == 'create-user':
            child.add_argument('--username', required=True)
            child.add_argument('--display-name', required=True)
            child.add_argument('--role', choices=('operator', 'admin'), required=True)
        elif name == 'reset-password':
            child.add_argument('--username', required=True)
        elif name == 'backup':
            child.add_argument('--out')
            child.add_argument('--keep', type=int)
        elif name == 'restore':
            child.add_argument('archive')
            child.add_argument('--owner', help='数据目录不存在时使用的服务账号（默认 ocr）')
        elif name == 'migrate-to-mysql':
            child.add_argument('--from', dest='source', required=True, help='含 ocr.db 的 SQLite 数据目录')
    return result


def read_password_stdin(stream=None, fallback_encoding=None):
    raw = (sys.stdin.buffer if stream is None else stream).readline()
    try:
        return raw.decode('utf-8-sig').rstrip('\r\n')
    except UnicodeDecodeError:
        return raw.decode(fallback_encoding or locale.getpreferredencoding()).rstrip('\r\n')


def initialize(db, security, args):
    if db.one("SELECT id FROM users WHERE role='admin' AND kind='person' AND disabled=0"):
        print('通过：数据库已初始化，管理员已存在')
        return
    username = args.admin_username or input('管理员用户名：').strip()
    if args.password_stdin:
        # Windows PowerShell 管道会在开头带 BOM，去掉以免密码与输入不一致。
        password = read_password_stdin()
    else:
        password = getpass.getpass('管理员密码：')
        if password != getpass.getpass('再次输入密码：'):
            raise ValueError('两次密码不一致')
    security.create_user(username, username, 'admin', password=password, must_change=False)
    print('通过：数据库已初始化，首个管理员已创建')


def snapshot_data(db, data, staging):
    """Online, batched database snapshot with independently pinned originals."""
    def pin(source, target):
        try:
            os.link(source, target)
        except OSError:
            # Filesystems without hard links still get a consistent snapshot.
            shutil.copy2(source, target)
        return target

    with maintenance_lock(data, blocking=True):
        source = sqlite3.connect(str(data / 'ocr.db'), isolation_level=None)
        destination = sqlite3.connect(str(staging / 'ocr.db'))
        try:
            source.backup(destination, pages=256)
            rows = destination.execute('SELECT image_path FROM pages WHERE image_path IS NOT NULL').fetchall()
        finally:
            destination.close()
            source.close()
        images = data / 'images'
        if images.exists():
            for path in [images] + list(images.rglob('*')):
                if path.is_symlink() or getattr(path.lstat(), 'st_file_attributes', 0) & 0x400:
                    raise ValueError('图片目录含链接，备份已停止')
            shutil.copytree(str(images), str(staging / 'images'), copy_function=pin)
        for row in rows:
            relative = PurePosixPath(row[0])
            if relative.is_absolute() or '..' in relative.parts or relative.parts[:1] != ('images',):
                raise ValueError('数据库中的图片路径无效，备份已停止')
            if not staging.joinpath(*relative.parts).is_file():
                raise ValueError('数据库引用的图片不存在，备份已停止')


def backup(db, config, output=None, keep=None):
    if keep is not None and keep < 1:
        raise ValueError('--keep 应为正整数')
    data = Path(config.data_dir).resolve()
    target = Path(output).resolve() if output else data / 'backups'
    target.mkdir(parents=True, exist_ok=True)
    # Pin links on the data volume even when --out points at another filesystem.
    with tempfile.TemporaryDirectory(prefix='.ocr-backup-', dir=str(data)) as temp:
        staging = Path(temp)
        complete = True
        if db.backend == 'mysql':
            complete = snapshot_mysql(config, data, staging)
        else:
            snapshot_data(db, data, staging)
        archive_path = target / ('ocr-backup-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '.tar.gz')
        while archive_path.exists():
            time.sleep(0.05)
            archive_path = target / ('ocr-backup-' + datetime.now().strftime('%Y%m%d-%H%M%S') + '.tar.gz')
        # Compression is deliberately outside the maintenance guard. Originals can now
        # be removed without losing their pinned snapshot bytes.
        descriptor, temporary = tempfile.mkstemp(prefix='.ocr-archive-', dir=str(target))
        os.close(descriptor)
        try:
            with tarfile.open(str(temporary), 'w:gz', dereference=False) as archive:
                for name in ('ocr.db', 'mysql.sql'):
                    if (staging / name).exists():
                        archive.add(str(staging / name), arcname=name)
                if (staging / 'images').exists():
                    archive.add(str(staging / 'images'), arcname='images')
            os.replace(str(temporary), str(archive_path))
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
    write(db, 'backup', detail={'archive': archive_path.name})
    if keep is not None:
        archives = sorted(target.glob('ocr-backup-*.tar.gz'), key=lambda p: p.name, reverse=True)
        for old in archives[keep:]:
            old.unlink()
    print(('通过：备份完成 ' if complete else '图片已归档：') + str(archive_path))
    if not complete:
        raise ValueError('数据库部分未备份，请由 DBA 备份或安装 mysqldump')
    return archive_path


def image_files(images):
    if not images.exists():
        return []
    paths = [images] + list(images.rglob('*'))
    for path in paths:
        if path.is_symlink() or getattr(path.lstat(), 'st_file_attributes', 0) & 0x400:
            raise ValueError('图片目录含链接，操作已停止')
        if not path.is_file() and not path.is_dir():
            raise ValueError('图片目录含不支持的文件类型')
    return paths


def snapshot_mysql(config, data, staging):
    with maintenance_lock(data, blocking=True) as acquired:
        if not acquired:
            raise ValueError('无法取得维护锁')
        image_files(data / 'images')
        if (data / 'images').exists():
            shutil.copytree(str(data / 'images'), str(staging / 'images'))
        executable = config.mysqldump_path or shutil.which('mysqldump')
        if not executable:
            return False
        command = [executable, '--no-defaults', '--single-transaction', '--routines=false',
                   '--set-gtid-purged=OFF', '--no-tablespaces', '--protocol=TCP', '--host=' + config.mysql_host,
                   '--port=' + str(config.mysql_port), '--user=' + config.mysql_user]
        command.append('--ssl-mode=' + ('VERIFY_CA' if config.mysql_ssl_ca else
                                       'REQUIRED' if config.mysql_ssl else 'DISABLED'))
        if config.mysql_ssl_ca:
            command.append('--ssl-ca=' + config.mysql_ssl_ca)
        command.extend(['--databases', config.mysql_database])
        try:
            with (staging / 'mysql.sql').open('wb') as destination:
                result = subprocess.run(command, stdout=destination, stderr=subprocess.PIPE,
                                        env=dict(os.environ, MYSQL_PWD=config.mysql_password))
            complete = result.returncode == 0
        except OSError:
            complete = False
        if not complete:
            (staging / 'mysql.sql').unlink(missing_ok=True)
        return complete


def process_exists(pid):
    if type(pid) is not int or pid <= 0:
        return True  # Invalid ownership information is unsafe to ignore.
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.OpenProcess.argtypes = [ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong]
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong)]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000, 0, pid)
        if not handle:
            # Access denied is evidence of a running process; invalid PID is not.
            return ctypes.get_last_error() != 87
        try:
            code = ctypes.c_ulong()
            return not kernel.GetExitCodeProcess(handle, ctypes.byref(code)) or code.value == 259
        finally:
            kernel.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def require_stopped(config):
    marker = Path(config.data_dir) / 'server.pid'
    host, port = config.host, config.port
    if marker.exists():
        try:
            metadata = json.loads(marker.read_text(encoding='utf-8'))
            if type(metadata) is int:
                metadata = {'pid': metadata}
            if not isinstance(metadata, dict) or process_exists(metadata.get('pid')):
                raise ValueError('服务仍在运行，请先停止服务')
            host, port = metadata.get('host', host), metadata.get('port', port)
        except (OSError, json.JSONDecodeError, TypeError):
            raise ValueError('无法确认服务状态，请先停止服务并检查 server.pid')
    hosts = ['127.0.0.1', '::1'] if host in ('0.0.0.0', '::') else [host]
    for candidate in hosts:
        try:
            with socket.create_connection((candidate, int(port)), timeout=0.3):
                raise ValueError('服务端口仍在监听，请先停止服务')
        except (ConnectionRefusedError, socket.timeout):
            continue
        except OSError as exc:
            # Unavailable IPv6 is harmless, while an unknown host is not proof of stop.
            if candidate == '::1':
                continue
            raise ValueError('无法检查服务端口') from exc


def safe_members(archive, mysql=False):
    names = set()
    aliases = set()
    reserved = {'con', 'prn', 'aux', 'nul'}
    reserved.update('com' + str(n) for n in range(1, 10))
    reserved.update('lpt' + str(n) for n in range(1, 10))
    for member in archive.getmembers():
        name = member.name
        parts = PurePosixPath(name).parts
        if (not parts or name.startswith('/') or '\\' in name or ':' in name or
                '..' in parts or member.issym() or member.islnk() or
                not (member.isdir() or member.isfile())):
            raise ValueError('备份包包含不安全路径或文件类型')
        if any(part.rstrip(' .') != part or part.split('.')[0].casefold() in reserved
               or any(ord(char) < 32 or char in '<>"|?*' for char in part) for part in parts):
            raise ValueError('备份包包含不安全文件名')
        allowed = ('mysql.sql', 'images') if mysql else ('ocr.db', 'images')
        if parts[0] not in allowed or (parts[0] != 'images' and (name != parts[0] or not member.isfile())):
            raise ValueError('备份包包含非数据文件')
        if name == 'images' and not member.isdir():
            raise ValueError('备份包的 images 必须是目录')
        alias = '/'.join(parts).casefold()
        if name in names or alias in aliases:
            raise ValueError('备份包包含重复路径')
        names.add(name)
        aliases.add(alias)
        yield member
    if not mysql and 'ocr.db' not in names:
        raise ValueError('备份包缺少数据库')


def service_owner(config, override=None):
    import pwd
    name = override or getattr(config, 'service_user', 'ocr')
    try:
        account = pwd.getpwnam(name)
    except KeyError as exc:
        raise ValueError('服务账号不存在：' + name) from exc
    return account.pw_uid, account.pw_gid


def restore(config, archive_path, owner_name=None):
    require_stopped(config)
    data = Path(config.data_dir).resolve()
    root = hasattr(os, 'geteuid') and os.geteuid() == 0
    owner = None
    if root:
        if data.exists():
            metadata = data.stat()
            owner = (metadata.st_uid, metadata.st_gid)
        else:
            owner = service_owner(config, owner_name)
    # A directory replacement is not safe for a filesystem root.
    if data == data.parent:
        raise ValueError('数据目录不能是磁盘根目录')
    data.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.ocr-restore-', dir=str(data.parent)) as temporary:
        staging = Path(temporary) / 'data'
        staging.mkdir()
        with tarfile.open(str(archive_path), 'r:gz') as archive:
            mysql = config.db_backend == 'mysql'
            members = list(safe_members(archive, mysql=mysql))
            for member in members:
                target = staging.joinpath(*PurePosixPath(member.name).parts)
                if member.isdir():
                    target.mkdir(parents=True, exist_ok=True)
                else:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    source = archive.extractfile(member)
                    if source is None:
                        raise ValueError('备份文件无法读取')
                    with source, target.open('xb') as destination:
                        shutil.copyfileobj(source, destination)
        if mysql:
            restore_mysql_images(config, staging, owner)
            return
        # Validate before moving any existing data.
        restored = sqlite3.connect(str(staging / 'ocr.db'))
        try:
            if restored.execute('PRAGMA integrity_check').fetchone()[0] != 'ok':
                raise ValueError('备份数据库完整性检查失败')
            versions = restored.execute('SELECT version FROM schema_version').fetchall()
            if not versions or any(type(row[0]) is not int or not 1 <= row[0] <= SCHEMA_VERSION for row in versions):
                raise ValueError('备份数据库版本不受支持')
            if restored.execute('PRAGMA foreign_key_check').fetchone() is not None:
                raise ValueError('备份数据库外键检查失败')
        finally:
            restored.close()
        # Apply explicit permissions before publishing the restored directory.
        for target in [staging] + list(staging.rglob('*')):
            os.chmod(str(target), 0o750 if target.is_dir() else 0o640)
            if root:
                os.chown(str(target), *owner)
        require_stopped(config)
        preserved = data.with_name(data.name + '.before-restore-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
        moved = False
        if data.exists():
            os.replace(str(data), str(preserved))
            moved = True
        try:
            os.replace(str(staging), str(data))
        except OSError:
            if moved:
                os.replace(str(preserved), str(data))
            raise
    print('通过：恢复完成，原数据已留存' if moved else '通过：恢复完成')


def restore_mysql_images(config, staging, owner):
    data = Path(config.data_dir).resolve()
    created = not data.exists()
    data.mkdir(parents=True, exist_ok=True)
    if created:
        os.chmod(str(data), 0o750)
        if owner is not None:
            os.chown(str(data), *owner)
    with maintenance_lock(data) as acquired:
        if not acquired:
            raise ValueError('维护任务正在运行')
        require_stopped(config)
        images = staging / 'images'
        if not images.exists():
            images.mkdir()
        for path in [images] + list(images.rglob('*')):
            os.chmod(str(path), 0o750 if path.is_dir() else 0o640)
            if owner is not None:
                os.chown(str(path), *owner)
        target = data / 'images'
        preserved = data / ('images.before-restore-' + datetime.now().strftime('%Y%m%d-%H%M%S-%f'))
        moved = target.exists()
        if moved:
            os.replace(str(target), str(preserved))
        try:
            os.replace(str(images), str(target))
        except OSError:
            if moved:
                os.replace(str(preserved), str(target))
            raise
    print('通过：图片恢复完成，原图片已留存' if moved else '通过：图片恢复完成')
    if (staging / 'mysql.sql').exists():
        print('数据库请由 DBA 用 mysql 客户端导入（归档内 mysql.sql），本命令未导入数据库')


def migrate_to_mysql(config, source_dir):
    if config.db_backend != 'mysql':
        raise ValueError('migrate-to-mysql 要求 db_backend=mysql')
    source = Path(source_dir).resolve()
    target = Path(config.data_dir).resolve()
    if not (source / 'ocr.db').is_file():
        raise ValueError('源数据目录缺少 ocr.db')
    require_stopped(config)
    target.mkdir(parents=True, exist_ok=True)
    with ExitStack() as stack:
        # Lock both image trees in stable order, including an in-place migration.
        for directory in sorted({source, target}, key=str):
            if not stack.enter_context(maintenance_lock(directory)):
                raise ValueError('维护任务正在运行')
        require_stopped(config)
        source_config = type('SourceConfig', (), dict(data_dir=str(source), host=config.host,
                                                     port=config.port))()
        require_stopped(source_config)
        with closing(sqlite3.connect(str(source / 'ocr.db'))) as probe:
            versions = probe.execute('SELECT version FROM schema_version').fetchall()
        if not versions or any(type(row[0]) is not int or not 1 <= row[0] <= SCHEMA_VERSION for row in versions):
            raise ValueError('源数据库 schema 版本不受支持，必须升级到 {}'.format(SCHEMA_VERSION))
        sqlite = stack.enter_context(closing(Database(str(source))))
        if sqlite.one('SELECT MIN(version) AS v FROM schema_version')['v'] != SCHEMA_VERSION:
            raise ValueError('源数据库 schema 版本必须为 {}'.format(SCHEMA_VERSION))
        db = stack.enter_context(closing(Database.from_config(config)))
        nonempty = [table for table in TABLES if db.one('SELECT COUNT(*) AS n FROM `' + table + '`')['n']]
        if nonempty:
            raise ValueError('目标数据库存在非空表：' + ', '.join(nonempty))
        # Explicit zero ids from SQLite must not trigger MySQL id generation.
        db.execute("SET SESSION sql_mode=CONCAT(@@sql_mode, ',NO_AUTO_VALUE_ON_ZERO')")
        source_images = source / 'images'
        paths = image_files(source_images)
        if source != target:
            image_files(target / 'images')
        # Keep one consistent source snapshot while committing each destination table.
        with sqlite.transaction():
            for table in TABLES:
                columns = [row['name'] for row in sqlite.query('PRAGMA table_info(`' + table + '`)')
                           if row['name'] != 'open_user_id']
                quoted = ','.join('`' + col + '`' for col in columns)
                cursor = sqlite.execute('SELECT ' + quoted + ' FROM `' + table + '`')
                def flush(rows):
                    sql = 'INSERT INTO `{}` ({}) VALUES '.format(table, quoted)
                    sql += ','.join('(' + ','.join('?' for _ in columns) + ')' for _ in rows)
                    db.execute(sql, [row[col] for row in rows for col in columns])

                with db.transaction():
                    # 按 500 行或约 4MB 分批：行内 DBA 可能调小 max_allowed_packet，长识别文本易超限。
                    batch, size = [], 0
                    for row in iter(cursor.fetchone, None):
                        batch.append(row)
                        size += sum(len(v.encode('utf-8')) if isinstance(v, str) else 8 for v in row)
                        if len(batch) >= 500 or size >= 4 * 1024 * 1024:
                            flush(batch)
                            batch, size = [], 0
                    if batch:
                        flush(batch)
            mismatch = False
            for table in TABLES:
                sql = 'SELECT COUNT(*) AS n FROM `' + table + '`'
                before, after = sqlite.one(sql)['n'], db.one(sql)['n']
                print('{}: SQLite={} MySQL={}'.format(table, before, after))
                mismatch = mismatch or before != after
            if mismatch:
                raise ValueError('迁移行数核对失败')
            for table in TABLES:
                if any(row['name'] == 'id' for row in sqlite.query('PRAGMA table_info(`' + table + '`)')):
                    next_id = (db.one('SELECT MAX(id) AS n FROM `' + table + '`')['n'] or 0) + 1
                    db.execute('ALTER TABLE `{}` AUTO_INCREMENT={}'.format(table, next_id))
            if source != target:
                for path in paths:
                    destination = target / 'images' / path.relative_to(source_images)
                    if path.is_dir():
                        destination.mkdir(parents=True, exist_ok=True)
                    elif not destination.exists():
                        with path.open('rb') as src, destination.open('xb') as dst:
                            shutil.copyfileobj(src, dst)
    print('通过：迁移完成，行数已核对，原 id 保留')


def mysql_checks(config):
    """Read-only preflight: checking an empty or damaged schema must not create it."""
    dialect = MysqlDialect(config)
    try:
        return mysql_schema_checks(dialect)
    except dialect.driver.Error as exc:
        code = exc.args[0] if exc.args and isinstance(exc.args[0], int) else 0
        raise ValueError('MySQL 数据库检查失败（{}）'.format(code)) from None


def mysql_schema_checks(dialect):
    with closing(dialect.connect(None)) as conn, conn.cursor() as cursor:
        cursor.execute('SELECT 1 AS n')
        results = [(cursor.fetchone()['n'] == 1, 'MySQL 连接与 SELECT 1')]
        cursor.execute('SELECT TABLE_NAME AS name FROM information_schema.TABLES WHERE TABLE_SCHEMA=DATABASE()')
        present = {row['name'] for row in cursor.fetchall()}
        missing = set(TABLES + ('schema_version',)) - present
        results.append((not missing, 'MySQL 表齐全' if not missing else 'MySQL 缺少表：' + ', '.join(sorted(missing))))
        if 'schema_version' in present:
            cursor.execute('SELECT version FROM schema_version')
            versions = cursor.fetchall()
            results.append((bool(versions) and all(row['version'] == SCHEMA_VERSION for row in versions), '数据库 schema 版本 {}'.format(SCHEMA_VERSION)))
        return results


def check(config, path=None):
    results = []
    try:
        loopback = ipaddress.ip_address(config.host).is_loopback
    except ValueError:
        loopback = config.host.lower() == 'localhost'
    if config.trusted_proxy and not loopback:
        results.append((False, 'trusted_proxy=true 时 host 必须为回环地址'))
    if loopback and not config.trusted_proxy:
        print('警告：若经 nginx 访问，所有用户将共用 127.0.0.1 计数，请加 --behind-proxy')
    if config.host in ('127.0.0.1', '::1', 'localhost') and not config.cookie_secure:
        print('警告：回环监听且 cookie_secure=false；经 HTTPS 反向代理访问时应打开 cookie_secure')
    if config.host in ('0.0.0.0', '::'):
        print('警告：监听全部网卡，建议经 nginx 提供 HTTPS 并限制直连来源')
    if path and sys.platform != 'win32':
        mode = Path(path).stat().st_mode & 0o777
        results.append((mode & 0o137 == 0, '配置文件权限（应为 0640 或更严格）'))
    else:
        results.append((True, '配置已验证'))
    data = Path(config.data_dir)
    try:
        data.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=str(data)) as probe:
            probe.write(b'permission-check')
            probe.flush()
        results.append((True, '数据目录可读写'))
    except OSError:
        results.append((False, '数据目录无法读写'))
    try:
        free = shutil.disk_usage(str(data if data.exists() else data.parent)).free
        results.append((free >= 100 * 1024 * 1024, '磁盘剩余 {} MiB（至少 100 MiB）'.format(free // 1048576)))
    except OSError:
        results.append((False, '无法读取磁盘空间'))
    owned_db = None
    try:
        if config.db_backend == 'mysql':
            results.extend(mysql_checks(config))
            if not all(passed for passed, reason in results):
                for passed, reason in results:
                    print(('通过：' if passed else '失败：') + reason)
                return 1
        if not hasattr(config, 'snapshot'):
            owned_db = Database.from_config(config)
            config = RuntimeSettings(owned_db, config)
        active_db = owned_db or config.db
        if active_db.backend == 'sqlite':
            versions = active_db.query('SELECT version FROM schema_version')
            results.append((bool(versions) and all(row['version'] == SCHEMA_VERSION for row in versions), '数据库 schema 版本 {}'.format(SCHEMA_VERSION)))
            rows = active_db.query('PRAGMA integrity_check')
            results.append((all(list(row.values()) == ['ok'] for row in rows), 'SQLite integrity_check'))
            results.append((not active_db.query('PRAGMA foreign_key_check'), 'SQLite foreign_key_check'))
        config = config.snapshot()
        result = dict(passed=True) if config.mock else probe_model(config, transport=recognize)
        reason = ('模拟模式，跳过模型连通性' if config.mock else
                  ('模型连接正常' if result['passed'] else '模型连接失败（{}）'.format(result.get('code', 'INTERNAL'))))
        results.append((result['passed'], reason))
    finally:
        if owned_db is not None:
            owned_db.close()
    for passed, reason in results:
        print(('通过：' if passed else '失败：') + reason)
    return 0 if all(passed for passed, reason in results) else 1


def main(argv=None):
    os.umask(0o027)
    args = parser().parse_args(argv)
    db = None
    try:
        config = load_config(args.config)
        config._config_path = args.config or (str(DEFAULT_PATH) if DEFAULT_PATH.exists() else None)
        if args.command == 'check':
            path = args.config or (DEFAULT_PATH if DEFAULT_PATH.exists() else None)
            return check(config, path)
        if args.command == 'restore':
            restore(config, args.archive, args.owner)
            return 0
        if args.command == 'migrate-to-mysql':
            migrate_to_mysql(config, args.source)
            return 0
        db = Database.from_config(config)
        db.migrate()
        config = RuntimeSettings(db, config)
        security = Security(db, config)
        if args.command == 'init':
            initialize(db, security, args)
        elif args.command == 'create-user':
            result = security.create_user(args.username, args.display_name, args.role)
            # Security returns (public user, one-time temporary password).
            print('临时密码： ' + result[1])
        elif args.command == 'reset-password':
            user = db.one('SELECT id FROM users WHERE username=?', (args.username,))
            if user is None:
                raise ValueError('用户不存在')
            print('临时密码： ' + security.reset_password(user['id']))
        elif args.command == 'backup':
            backup(db, config, args.out, args.keep)
        elif args.command == 'purge-now':
            count = purge(db, Storage(config.data_dir), config)
            print('通过：清理完成，删除 {} 张页图'.format(count))
        return 0
    except (ValueError, OSError, sqlite3.Error, tarfile.TarError, ServiceError) as exc:
        # Never expose arbitrary upstream responses, credentials or tracebacks.
        message = exc.message if isinstance(exc, ServiceError) else str(exc)
        password = getattr(locals().get('config'), 'mysql_password', '')
        if password:
            message = message.replace(password, '***')
        print('失败：' + message, file=sys.stderr)
        return 1
    finally:
        if db is not None:
            db.close()


if __name__ == '__main__':
    sys.exit(main())
