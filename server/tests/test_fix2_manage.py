"""Regression checks for maintenance CLI input and proxy configuration."""
import contextlib
import io
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from server import manage
from server.config import load_config


class ManageFix2Tests(unittest.TestCase):
    def test_password_stdin_reads_bytes_with_bom_chinese_and_crlf(self):
        for raw, expected in [(b'\xef\xbb\xbfPass1234\r\n', 'Pass1234'),
                              ('中文Pass1234\r\n'.encode('utf-8'), '中文Pass1234')]:
            class DB:
                def one(self, sql):
                    return None
            class Security:
                def create_user(self, *args, **kwargs):
                    self.password = kwargs['password']
            security = Security()
            stream = SimpleNamespace(buffer=io.BytesIO(raw))
            with patch.object(manage.sys, 'stdin', stream), contextlib.redirect_stdout(io.StringIO()):
                manage.initialize(DB(), security, SimpleNamespace(admin_username='admin', password_stdin=True))
            self.assertEqual(security.password, expected)

    def test_password_stdin_falls_back_to_locale(self):
        self.assertEqual(manage.read_password_stdin(io.BytesIO('中文Pass1234\r\n'.encode('gb18030')),
                                                  fallback_encoding='gb18030'), '中文Pass1234')

    def test_proxy_requires_loopback_and_warns_without_trust(self):
        with tempfile.TemporaryDirectory() as temp:
            config = load_config(environ={'OCR_MOCK': 'true', 'OCR_DATA_DIR': temp})
            config.host, config.trusted_proxy = '0.0.0.0', True
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(manage.check(config), 1)
            self.assertIn('trusted_proxy', output.getvalue())
            config.host, config.trusted_proxy = '127.0.0.1', False
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(manage.check(config), 0)
            self.assertIn('所有用户将共用 127.0.0.1 计数，请加 --behind-proxy', output.getvalue())

    def test_restore_owner_option(self):
        args = manage.parser().parse_args(['restore', 'backup.tar.gz', '--owner', 'serviceocr'])
        self.assertEqual(args.owner, 'serviceocr')

    def test_missing_data_owner_uses_service_account_and_rejects_absent(self):
        account = SimpleNamespace(pw_uid=234, pw_gid=345)
        with patch.dict('sys.modules', {'pwd': SimpleNamespace(getpwnam=lambda name: account)}):
            self.assertEqual(manage.service_owner(SimpleNamespace(service_user='serviceocr')), (234, 345))
        def missing(name):
            raise KeyError(name)
        with patch.dict('sys.modules', {'pwd': SimpleNamespace(getpwnam=missing)}), self.assertRaises(ValueError):
            manage.service_owner(SimpleNamespace())

    def test_root_restore_missing_account_fails_before_changing_data(self):
        from pathlib import Path
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp) / 'missing'
            config = SimpleNamespace(data_dir=str(data), service_user='absent')
            with patch.object(manage, 'require_stopped'), \
                    patch.object(manage.os, 'geteuid', return_value=0, create=True), \
                    patch.object(manage, 'service_owner', side_effect=ValueError('服务账号不存在')):
                with self.assertRaisesRegex(ValueError, '服务账号不存在'):
                    manage.restore(config, Path(temp) / 'unused.tar.gz')
            self.assertFalse(data.exists())
