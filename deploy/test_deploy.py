"""Offline deployment acceptance tests; no privileged installation."""
import pathlib
import subprocess
import tarfile
import tempfile
import unittest
import sys
import shutil
import io

ROOT = pathlib.Path(__file__).resolve().parents[1]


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

    def test_missing_runtime_rejected(self):
        result = subprocess.run(['python', str(ROOT / 'deploy/package.py'), '--with-python', str(ROOT / 'missing-runtime')], capture_output=True)
        self.assertNotEqual(result.returncode, 0)


if __name__ == '__main__':
    unittest.main()
