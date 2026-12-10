"""Offline deployment acceptance tests; no privileged installation."""
import json
import pathlib
import subprocess
import tarfile
import tempfile
import zipfile
import unittest
import sys
import shutil
import io
import os
import contextlib
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class SecurityRevisionTests(unittest.TestCase):
    def test_manage_sets_restrictive_umask(self):
        from server import manage
        from server.config import load_config
        config = load_config(environ={'OCR_MOCK': 'true'})
        with patch.object(manage.os, 'umask') as umask, patch.object(manage, 'load_config', return_value=config), \
                patch.object(manage, 'check', return_value=0):
            self.assertEqual(manage.main(['check']), 0)
        umask.assert_called_once_with(0o027)

    def test_restore_missing_data_uses_service_account_owner(self):
        from server import manage
        from server.db import Database
        from server.config import load_config
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            source = root / 'source'
            db = Database(source)
            db.close()
            archive_path = root / 'restore.tar.gz'
            with tarfile.open(str(archive_path), 'w:gz') as archive:
                archive.add(str(source / 'ocr.db'), arcname='ocr.db')
            config = load_config(environ={'OCR_DATA_DIR': str(root / 'new-data'), 'OCR_MOCK': 'true'})
            config._config_path = str(root / 'config.json')
            with patch.object(manage, 'require_stopped'), patch.object(manage.os, 'geteuid', return_value=0, create=True), \
                    patch.object(manage, 'service_owner', return_value=(123, 456)) as account, \
                    patch.object(manage.os, 'chown', create=True) as chown:
                manage.restore(config, archive_path)
            self.assertTrue((root / 'new-data/ocr.db').is_file())
            account.assert_called_once_with(config, None)
            self.assertTrue(all(call.args[1:] == (123, 456) for call in chown.call_args_list))

    def test_existing_config_key_file_updates_and_strips_cr(self):
        bash = shutil.which('bash')
        if not bash:
            self.skipTest('bash unavailable')
        import json
        with tempfile.TemporaryDirectory(dir=str(ROOT)) as temp:
            directory = pathlib.Path(temp)
            (directory / 'config.json').write_text(json.dumps({'api_key': 'old', 'model': 'keep'}), encoding='utf-8')
            (directory / 'key').write_bytes(b'replacement-key\r\n')
            relative = directory.relative_to(ROOT).as_posix()
            command = ('source deploy/common.sh; PYTHON=python; '
                       'chown() { [[ "$1" == root:ocr ]]; }; '
                       'chmod() { [[ "$1" == 0640 ]]; }; '
                       'update_install_config "' + relative + '/config.json" "' + relative + '/key" 1')
            result = subprocess.run([bash, '-c', command], cwd=str(ROOT), capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            config = json.loads((directory / 'config.json').read_text(encoding='utf-8'))
            self.assertEqual(config['api_key'], 'replacement-key')
            self.assertEqual(config['model'], 'keep')
            self.assertTrue(config['cookie_secure'])
            self.assertTrue(config['trusted_proxy'])

    def test_proxy_update_rejects_non_loopback_without_replacing_config(self):
        bash = shutil.which('bash')
        if not bash:
            self.skipTest('bash unavailable')
        with tempfile.TemporaryDirectory(dir=str(ROOT)) as temp:
            directory = pathlib.Path(temp)
            path = directory / 'config.json'
            original = '{"host":"0.0.0.0","api_key":"keep"}'
            path.write_text(original, encoding='utf-8')
            relative = path.relative_to(ROOT).as_posix()
            result = subprocess.run([bash, '-c', 'source deploy/common.sh; PYTHON=python; '
                                     'update_install_config "' + relative + '" "" 1'],
                                    cwd=str(ROOT), capture_output=True)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(path.read_text(encoding='utf-8'), original)

    def test_restore_reapplies_permissions_and_original_owner(self):
        from server import manage
        from server.db import Database
        from server.config import load_config
        with tempfile.TemporaryDirectory() as temp:
            root = pathlib.Path(temp)
            data = root / 'data'
            db = Database(data)
            db.close()
            image = data / 'images/picture.png'
            image.parent.mkdir()
            image.write_bytes(b'fictional-image')
            archive_path = root / 'restore.tar.gz'
            with tarfile.open(str(archive_path), 'w:gz') as archive:
                archive.add(str(data / 'ocr.db'), arcname='ocr.db')
                archive.add(str(data / 'images'), arcname='images')
            config = load_config(environ={'OCR_DATA_DIR': str(data), 'OCR_MOCK': 'true'})
            owner = data.stat()
            original_chmod = manage.os.chmod
            modes = []
            def chmod(path, mode):
                modes.append((pathlib.Path(path).name, mode))
                original_chmod(path, mode)
            with patch.object(manage, 'require_stopped'), patch.object(manage.os, 'chmod', side_effect=chmod), \
                    patch.object(manage.os, 'geteuid', return_value=0, create=True), \
                    patch.object(manage.os, 'chown', create=True) as chown:
                manage.restore(config, archive_path)
            self.assertIn(('data', 0o750), modes)
            self.assertIn(('ocr.db', 0o640), modes)
            self.assertIn(('picture.png', 0o640), modes)
            self.assertGreaterEqual(chown.call_count, 4)
            self.assertTrue(all(call.args[1:] == (owner.st_uid, owner.st_gid) for call in chown.call_args_list))
            # Windows has no POSIX permission semantics; explicit calls above
            # still prove the restore path applies the Linux policy.
            if os.name != 'nt':
                self.assertEqual(data.stat().st_mode & 0o777, 0o750)
                self.assertEqual((data / 'ocr.db').stat().st_mode & 0o777, 0o640)

    def test_credentials_reject_group_and_world_access_and_links(self):
        bash = shutil.which('bash')
        if not bash:
            self.skipTest('bash unavailable')
        # Drive the actual shell validator using controlled mode metadata so the
        # test is meaningful on NTFS as well as a POSIX filesystem.
        for mode, expected in [('600', 0), ('400', 0), ('640', 1), ('604', 1), ('644', 1)]:
            command = ('source deploy/common.sh; stat() { printf "%s\\n" ' + mode + '; }; '
                       'validate_secret_file deploy/common.sh')
            result = subprocess.run([bash, '-c', command], cwd=str(ROOT), capture_output=True)
            self.assertEqual(result.returncode, expected, result.stderr)
        for argument in ('--api-key', '--api-key-file', '--admin-password-file'):
            result = subprocess.run([bash, 'deploy/install.sh', argument], cwd=str(ROOT), capture_output=True)
            self.assertNotEqual(result.returncode, 0)

    def test_backup_is_online_batched_and_does_not_hold_writer(self):
        from server import manage
        from server.db import Database
        with tempfile.TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
            root = pathlib.Path(temp)
            db = stack.enter_context(contextlib.closing(Database(root / 'data')))
            staging = root / 'staging'
            staging.mkdir()
            original = manage.sqlite3.connect
            calls = []
            class Connection:
                def __init__(self, conn):
                    self.conn = conn
                def __getattr__(self, name):
                    return getattr(self.conn, name)
                def backup(self, destination, **kwargs):
                    calls.append(kwargs.get('pages'))
                    writer = original(str(db.path), timeout=0.05, isolation_level=None)
                    try:
                        writer.execute('BEGIN IMMEDIATE')
                        writer.rollback()
                    finally:
                        writer.close()
                    self.conn.backup(destination.conn, **kwargs)
            with patch.object(manage.sqlite3, 'connect', side_effect=lambda *a, **k: Connection(original(*a, **k))):
                manage.snapshot_data(db, db.data_dir, staging)
            self.assertEqual(calls, [256])

    def test_backup_holds_cleanup_marker_and_releases_on_failure(self):
        from server import manage
        from server.db import Database
        with tempfile.TemporaryDirectory() as temp, contextlib.ExitStack() as stack:
            root = pathlib.Path(temp)
            db = stack.enter_context(contextlib.closing(Database(root / 'data')))
            staging = root / 'staging'
            staging.mkdir()
            original = manage.sqlite3.connect
            def opening(*args, **kwargs):
                self.assertTrue((db.data_dir / '.maintenance.lock').is_dir())
                raise OSError('controlled failure')
            with patch.object(manage.sqlite3, 'connect', side_effect=opening), self.assertRaises(OSError):
                manage.snapshot_data(db, db.data_dir, staging)
            self.assertFalse((db.data_dir / '.maintenance.lock').exists())

    def test_check_emits_deployment_warnings(self):
        from server import manage
        from server.config import load_config
        with tempfile.TemporaryDirectory() as temp:
            config = load_config(environ={'OCR_DATA_DIR': temp, 'OCR_MOCK': 'true'})
            for host, expected in [('127.0.0.1', 'HTTPS'), ('0.0.0.0', 'nginx')]:
                config.host = host
                output = io.StringIO()
                with contextlib.redirect_stdout(output):
                    self.assertEqual(manage.check(config), 0)
                self.assertIn('警告', output.getvalue())
                self.assertIn(expected, output.getvalue())
            config.host, config.cookie_secure, config.trusted_proxy = '127.0.0.1', True, True
            output = io.StringIO()
            with contextlib.redirect_stdout(output):
                self.assertEqual(manage.check(config), 0)
            self.assertNotIn('警告', output.getvalue())

    def test_nginx_limits_and_service_hardening(self):
        nginx = (ROOT / 'deploy/nginx.conf.example').read_text(encoding='utf-8')
        for item in ('client_max_body_size 24m', 'client_body_timeout 60s', 'server_tokens off',
                     'rate=10r/m', 'rate=20r/s', 'location = /api/auth/login', 'limit_req zone=ocr_login', 'burst='):
            self.assertIn(item, nginx)
        unit = (ROOT / 'deploy/ocr-workbench.service').read_text(encoding='utf-8')
        for item in ('CapabilityBoundingSet=', 'PrivateDevices=yes', 'RestrictNamespaces=yes',
                     'ProtectKernelModules=yes', 'LockPersonality=yes', 'SystemCallFilter=@system-service'):
            self.assertIn(item, unit)
        self.assertNotIn('MemoryDenyWriteExecute', unit)

    def test_old_systemd_rendering_and_secret_permission_validation(self):
        bash = shutil.which('bash')
        if not bash:
            self.skipTest('bash unavailable')
        command = 'source deploy/common.sh; render_service 219 deploy/ocr-workbench.service'
        result = subprocess.run([bash, '-c', command], cwd=str(ROOT), capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for unsupported in (b'RestrictNamespaces=', b'LockPersonality=', b'ProtectKernelModules=', b'SystemCallFilter='):
            self.assertNotIn(unsupported, result.stdout)
        self.assertIn(b'ProtectSystem=full', result.stdout)
        self.assertIn(b'PrivateDevices=yes', result.stdout)
        script = (ROOT / 'deploy/install.sh').read_text(encoding='utf-8')
        self.assertNotIn('--api-key)', script)
        self.assertIn('--api-key-file', script)
        self.assertIn('--behind-proxy', script)
        result = subprocess.run([bash, 'deploy/install.sh', '--dry-run', '--behind-proxy', '--api-key-file', '/missing'], cwd=str(ROOT), capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)



class PackageTests(unittest.TestCase):
    def test_runtime_archive_and_architecture(self):
        with tempfile.TemporaryDirectory() as temp:
            source = pathlib.Path(temp) / 'python.tar.gz'
            with tarfile.open(str(source), 'w:gz') as archive:
                data = bytearray(64)
                data[:6] = b'\x7fELF\x02\x01'
                data[18:20] = (183).to_bytes(2, 'little')
                member = tarfile.TarInfo('python/bin/python3')
                member.size, member.mode = len(data), 0o755
                archive.addfile(member, io.BytesIO(data))
                member = tarfile.TarInfo('python/lib/runtime-helper.sh')
                data = b'#!/bin/sh\r\nexit 0\r\n'
                member.size, member.mode = len(data), 0o644
                archive.addfile(member, io.BytesIO(data))
            output = pathlib.Path(temp) / 'package.tar.gz'
            command = [sys.executable, str(ROOT / 'deploy/package.py'), '--with-python', str(source), '--arch', 'aarch64', '--output', str(output)]
            result = subprocess.run(command, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            with tarfile.open(str(output)) as archive:
                self.assertTrue(archive.getmember('runtime/python/bin/python3').mode & 0o111)
                member = archive.getmember('runtime/python/lib/runtime-helper.sh')
                self.assertTrue(member.mode & 0o111)
                self.assertNotIn(b'\r', archive.extractfile(member).read())
            command[command.index('aarch64')] = 'x86_64'
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)

    def test_unsafe_runtime_archive_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            source = pathlib.Path(temp) / 'unsafe.tar.gz'
            with tarfile.open(str(source), 'w:gz') as archive:
                member = tarfile.TarInfo('python/../../escape')
                archive.addfile(member, io.BytesIO(b''))
            result = subprocess.run([sys.executable, str(ROOT / 'deploy/package.py'), '--with-python', str(source), '--output', str(pathlib.Path(temp) / 'out.tar.gz')], capture_output=True)
            self.assertNotEqual(result.returncode, 0)

    def test_shell_dry_run_and_bad_argument(self):
        bash = shutil.which('bash')
        if not bash:
            self.skipTest('bash unavailable')
        for name in ('install', 'upgrade', 'uninstall'):
            result = subprocess.run([bash, 'deploy/' + name + '.sh', '--dry-run'], cwd=str(ROOT), capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn(b'DRY-RUN', result.stdout)
        result = subprocess.run([bash, 'deploy/install.sh', '--port'], cwd=str(ROOT), capture_output=True)
        self.assertNotEqual(result.returncode, 0)

    def test_all_shell_syntax_and_build_dry_run(self):
        bash = shutil.which('bash')
        if not bash:
            self.skipTest('bash unavailable')
        for path in [ROOT / 'build-linux.sh'] + list((ROOT / 'deploy').glob('*.sh')):
            result = subprocess.run([bash, '-n', str(path)], capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
        result = subprocess.run([sys.executable, str(ROOT / 'deploy/package.py'), '--dry-run'], capture_output=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(b'DRY-RUN', result.stdout)

    def test_local_runtime_included(self):
        with tempfile.TemporaryDirectory() as temp:
            runtime = pathlib.Path(temp) / 'python'
            (runtime / 'bin').mkdir(parents=True)
            data = bytearray(64)
            data[:6] = b'\x7fELF\x02\x01'
            data[18:20] = (62).to_bytes(2, 'little')
            (runtime / 'bin/python3').write_bytes(data)
            output = pathlib.Path(temp) / 'runtime.tar.gz'
            subprocess.run([sys.executable, str(ROOT / 'deploy/package.py'), '--with-python', str(runtime), '--output', str(output)], check=True)
            with tarfile.open(str(output)) as archive:
                self.assertTrue(archive.getmember('runtime/python/bin/python3').mode & 0o111)

    def test_package_and_reproducible_permissions(self):
        with tempfile.TemporaryDirectory() as temp:
            output = pathlib.Path(temp) / 'package.tar.gz'
            subprocess.run(['python', str(ROOT / 'deploy/package.py'), '--output', str(output)], check=True)
            with tarfile.open(str(output)) as archive:
                names = archive.getnames()
                for required in ('server/app.py', 'web/index.html', 'deploy/install.sh', 'VERSION'):
                    self.assertIn(required, names)
                for member in archive.getmembers():
                    self.assertFalse(set(pathlib.PurePosixPath(member.name).parts) & {'tests', '__pycache__', 'data', 'config.json'})
                    if member.name.endswith('.sh'):
                        self.assertTrue(member.mode & 0o111)
                        self.assertNotIn(b'\r', archive.extractfile(member).read())
                extracted = pathlib.Path(temp) / 'extracted'
                archive.extractall(str(extracted))
            validator = extracted / 'deploy/validate.py'
            command = [sys.executable, str(validator), str(extracted)]
            self.assertEqual(subprocess.run(command, capture_output=True).returncode, 0)
            (extracted / 'VERSION').write_text('tampered', encoding='utf-8')
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)

    def _wheel(self, directory, name, files):
        path = pathlib.Path(directory) / name
        with zipfile.ZipFile(str(path), 'w') as archive:
            for member, data in files.items():
                archive.writestr(member, data)
        return path

    def test_wheels_extracted_to_lib_and_tags_checked(self):
        with tempfile.TemporaryDirectory() as temp:
            wheels = pathlib.Path(temp) / 'wheels'
            wheels.mkdir()
            self._wheel(wheels, 'pypdfium2-4.30.1-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl',
                        {'pypdfium2/__init__.py': b'', 'pypdfium2/__pycache__/x.pyc': b''})
            self._wheel(wheels, 'pillow-10.4.0-cp312-cp312-manylinux_2_17_x86_64.manylinux2014_x86_64.whl',
                        {'PIL/Image.py': b'x = 1'})
            output = pathlib.Path(temp) / 'out.tar.gz'
            command = [sys.executable, str(ROOT / 'deploy/package.py'), '--with-wheels', str(wheels), '--output', str(output)]
            result = subprocess.run(command, capture_output=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            with tarfile.open(str(output)) as archive:
                names = archive.getnames()
                manifest = json.loads(archive.extractfile('deploy/manifest.json').read())
            self.assertIn('lib/pypdfium2/__init__.py', names)
            self.assertIn('lib/PIL/Image.py', manifest)
            self.assertNotIn('lib/pypdfium2/__pycache__/x.pyc', names)
            # 架构不符、Python 版本不符、路径越界都拒绝
            command[command.index('--output')] = '--arch'
            command[command.index('--arch') + 1] = 'aarch64'
            self.assertNotEqual(subprocess.run(command, capture_output=True).returncode, 0)
            for name, files in (('pillow-10.4.0-cp38-cp38-manylinux2014_x86_64.whl', {'PIL/a.py': b''}),
                                ('evil-1.0-py3-none-manylinux2014_x86_64.whl', {'../escape.py': b''})):
                bad = pathlib.Path(temp) / name.split('-')[0]
                bad.mkdir()
                self._wheel(bad, name, files)
                result = subprocess.run([sys.executable, str(ROOT / 'deploy/package.py'), '--with-wheels', str(bad),
                                         '--output', str(pathlib.Path(temp) / 'bad.tar.gz')], capture_output=True)
                self.assertNotEqual(result.returncode, 0, name)

    def test_package_without_wheels_warns(self):
        result = subprocess.run([sys.executable, str(ROOT / 'deploy/package.py'), '--dry-run'], capture_output=True)
        self.assertIn('--with-wheels'.encode(), result.stdout)

    def test_missing_runtime_rejected(self):
        result = subprocess.run(['python', str(ROOT / 'deploy/package.py'), '--with-python', str(ROOT / 'missing-runtime')], capture_output=True)
        self.assertNotEqual(result.returncode, 0)


if __name__ == '__main__':
    unittest.main()
