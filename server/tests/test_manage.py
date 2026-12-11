"""Maintenance CLI behavior, using isolated data and mock configuration."""
from dbfixture import database, configure, sqlite_only, MYSQL
import io
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import socket
import subprocess
import sys
import tarfile
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from server import manage
from server.config import load_config
from server.db import Database, now


ROOT = Path(__file__).resolve().parents[2]


class ManageTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.data = self.root / 'data'
        self.config = self.root / 'config.json'
        self.config.write_text(json.dumps(dict(data_dir=str(self.data), mock=True,
                                               host='127.0.0.1', port=65419)), encoding='utf-8')
        config = configure(self, load_config(self.config, environ={}))
        self.config.write_text(json.dumps({key: value for key, value in vars(config).items()
                                           if not key.startswith('_')}), encoding='utf-8')

    def command(self, *arguments, input_text=None):
        env = {key: value for key, value in os.environ.items() if not key.startswith('OCR_')}
        return subprocess.run([sys.executable, str(ROOT / 'server/manage.py')] + list(arguments) +
                              ['--config', str(self.config)], input=input_text,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding='utf-8',
                              env=dict(env, PYTHONIOENCODING='utf-8'), timeout=12)

    def init(self):
        result = self.command('init', '--admin-username', 'rootadmin', '--password-stdin',
                              input_text='Initial12345\n')
        self.assertEqual(result.returncode, 0, result.stderr)
        return result

    def query(self, sql, args=()):
        with closing(Database.from_config(load_config(self.config, environ={}))) as db:
            return db.query(sql, args)

    def test_init_idempotent_and_password_not_echoed(self):
        result = self.init()
        self.assertNotIn('Initial12345', result.stdout + result.stderr)
        users = self.query('SELECT * FROM users')
        self.assertEqual(len(users), 1)
        self.assertEqual(users[0]['username'], 'rootadmin')
        self.assertEqual(users[0]['must_change_password'], 0)
        self.assertNotEqual(users[0]['password_hash'], 'Initial12345')
        self.init()
        self.assertEqual(len(self.query('SELECT * FROM users')), 1)

    def test_create_reset_and_unlock(self):
        self.init()
        created = self.command('create-user', '--username', 'worker', '--display-name', 'Test Worker',
                               '--role', 'operator')
        self.assertEqual(created.returncode, 0, created.stderr)
        password = created.stdout.strip().split()[-1]
        self.assertEqual(len(password), 12)
        user = self.query('SELECT * FROM users WHERE username=?', ('worker',))[0]
        self.assertEqual(user['must_change_password'], 1)
        with closing(Database.from_config(load_config(self.config, environ={}))) as db:
            with db.transaction():
                db.execute("UPDATE users SET failed_count=5, locked_until='2099-01-01T00:00:00+00:00' WHERE id=?", (user['id'],))
        reset = self.command('reset-password', '--username', 'worker')
        self.assertEqual(reset.returncode, 0, reset.stderr)
        new_user = self.query('SELECT * FROM users WHERE id=?', (user['id'],))[0]
        self.assertNotEqual(new_user['password_hash'], user['password_hash'])
        self.assertEqual(new_user['failed_count'], 0)
        self.assertIsNone(new_user['locked_until'])
        self.assertEqual(self.command('reset-password', '--username', 'absent').returncode, 1)

    @sqlite_only
    def test_backup_purge_check_and_restore(self):
        self.init()
        regions = json.dumps([dict(bbox=[0, 0, 1, 1], start=0, end=4)])
        with closing(Database(str(self.data))) as db:
            db.execute("INSERT INTO batches(id,user_id,status) VALUES(1,1,'open')")
            db.execute("INSERT INTO documents(id,batch_id,user_id,name,page_count) VALUES(1,1,1,'ground',1)")
            db.execute("INSERT INTO pages(document_id,page_no,status,text,model_text,regions) "
                       "VALUES(1,1,'done','text','text',?)", (regions,))
        image = self.data / 'images/2026/01/example.png'
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(b'\x89PNG\r\n\x1a\nexample')
        result = self.command('backup', '--keep', '1')
        self.assertEqual(result.returncode, 0, result.stderr)
        archives = list((self.data / 'backups').glob('ocr-backup-*.tar.gz'))
        self.assertEqual(len(archives), 1)
        with tarfile.open(str(archives[0]), 'r:gz') as archive:
            self.assertIn('ocr.db', archive.getnames())
            self.assertIn('images/2026/01/example.png', archive.getnames())
        self.assertEqual(len(self.query("SELECT * FROM audit_log WHERE action='backup'")), 1)
        self.assertEqual(self.command('purge-now').returncode, 0)
        self.assertEqual(len(self.query("SELECT * FROM audit_log WHERE action='image_purge'")), 0)
        check = self.command('check')
        self.assertEqual(check.returncode, 0, check.stderr + check.stdout)
        self.assertIn('通过', check.stdout)
        archive_path = self.root / 'restore.tar.gz'
        archive_path.write_bytes(archives[0].read_bytes())
        self.command('create-user', '--username', 'later', '--display-name', 'Later', '--role', 'operator')
        restored = self.command('restore', str(archive_path))
        self.assertEqual(restored.returncode, 0, restored.stderr)
        self.assertEqual(len(self.query('SELECT * FROM users')), 1)
        self.assertEqual(self.query('SELECT version FROM schema_version')[0]['version'], 12)
        self.assertEqual(self.query('SELECT regions FROM pages')[0]['regions'], regions)
        self.assertTrue(list(self.root.glob('data.before-restore-*')))

    @sqlite_only
    def test_restore_rejects_unsafe_archive_and_running_service(self):
        self.init()
        archive_path = self.root / 'unsafe.tar.gz'
        with tarfile.open(str(archive_path), 'w:gz') as archive:
            member = tarfile.TarInfo('../outside')
            member.size = 3
            archive.addfile(member, io.BytesIO(b'bad'))
        result = self.command('restore', str(archive_path))
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.root / 'outside').exists())
        self.assertTrue((self.data / 'ocr.db').exists())
        (self.data / 'server.pid').write_text(json.dumps(dict(pid=os.getpid(), host='127.0.0.1',
                                                              port=65419)), encoding='utf-8')
        result = self.command('restore', str(archive_path))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('服务', result.stderr)

    def test_check_bad_config_and_init_bad_password_fail(self):
        result = self.command('init', '--admin-username', 'admin', '--password-stdin', input_text='weak\n')
        self.assertNotEqual(result.returncode, 0)
        self.config.write_text('{', encoding='utf-8')
        result = self.command('check')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('失败', result.stdout + result.stderr)

    @sqlite_only
    def test_backup_retention_and_invalid_keep(self):
        self.init()
        self.assertEqual(self.command('backup', '--keep', '0').returncode, 1)
        self.assertFalse(list((self.data / 'backups').glob('*.tar.gz')))
        self.assertEqual(self.command('backup').returncode, 0)
        self.assertEqual(self.command('backup', '--keep', '1').returncode, 0)
        self.assertEqual(len(list((self.data / 'backups').glob('ocr-backup-*.tar.gz'))), 1)
        self.assertEqual(len(self.query("SELECT id FROM audit_log WHERE action='backup'")), 2)

    @sqlite_only
    def test_restore_rejects_listening_port_without_pid_file(self):
        self.init()
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            listener.listen(1)
            self.config.write_text(json.dumps(dict(data_dir=str(self.data), mock=True,
                                                   host='127.0.0.1', port=listener.getsockname()[1])),
                                   encoding='utf-8')
            result = self.command('restore', str(self.root / 'absent.tar.gz'))
            self.assertEqual(result.returncode, 1)
            self.assertIn('端口', result.stderr)

    def test_check_uses_local_upstream_and_hides_upstream_body(self):
        class FakeModel(BaseHTTPRequestHandler):
            status = 200

            def log_message(self, *args):
                pass

            def do_POST(self):
                self.rfile.read(int(self.headers['Content-Length']))
                self.send_response(self.status)
                self.end_headers()
                body = (json.dumps({'choices': [{'message': {'content': 'probe'}, 'finish_reason': 'stop'}]})
                        if self.status == 200 else 'private-recognition-text')
                self.wfile.write(body.encode('utf-8'))

        server = ThreadingHTTPServer(('127.0.0.1', 0), FakeModel)
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            self.config.write_text(json.dumps(dict(data_dir=str(self.data), mock=False,
                                                   api_url='http://127.0.0.1:{}/v1/chat/completions'.format(server.server_port))),
                                   encoding='utf-8')
            result = self.command('check')
            self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
            self.assertIn('模型连接正常', result.stdout)
            FakeModel.status = 500
            result = self.command('check')
            self.assertEqual(result.returncode, 1)
            self.assertNotIn('private-recognition-text', result.stdout + result.stderr)
        finally:
            server.shutdown()
            server.server_close()
            thread.join()

    @sqlite_only
    def test_backup_keeps_snapshot_images_when_original_is_deleted(self):
        self.init()
        config = load_config(str(self.config), {})
        db = database(self, str(self.data))
        self.addCleanup(db.close)
        relative = 'images/2026/01/snapshot.png'
        image = self.data / relative
        image.parent.mkdir(parents=True, exist_ok=True)
        image.write_bytes(b'original-image')
        with db.transaction():
            batch = db.execute("INSERT INTO batches(user_id,status,created_at) VALUES (1,'open',?)", (now(),)).lastrowid
            document = db.execute('''INSERT INTO documents(batch_id,user_id,name,page_count,created_at)
                                     VALUES (?,1,'snapshot',1,?)''', (batch, now())).lastrowid
            page = db.execute("INSERT INTO pages(document_id,page_no,status,image_path) VALUES (?,1,'done',?)",
                              (document, relative)).lastrowid
        open_tar = tarfile.open

        def purge_before_compression(*args, **kwargs):
            if args[1] == 'w:gz':
                # A separate connection proves compression released its writer
                # guard, just as an independent server process would require.
                with closing(sqlite3.connect(str(self.data / 'ocr.db'), timeout=0)) as concurrent:
                    with concurrent:
                        concurrent.execute('BEGIN IMMEDIATE')
                        image.unlink()
                        concurrent.execute('UPDATE pages SET image_path=NULL,image_purged_at=? WHERE id=?', (now(), page))
            return open_tar(*args, **kwargs)

        with patch.object(manage.tarfile, 'open', side_effect=purge_before_compression):
            archive_path = manage.backup(db, config)
        with tarfile.open(str(archive_path), 'r:gz') as archive:
            self.assertIn(relative, archive.getnames())
            self.assertEqual(archive.extractfile(relative).read(), b'original-image')
            snapshot = self.root / 'snapshot.db'
            snapshot.write_bytes(archive.extractfile('ocr.db').read())
        with closing(sqlite3.connect(str(snapshot))) as conn:
            self.assertEqual(conn.execute('SELECT image_path FROM pages WHERE id=?', (page,)).fetchone()[0], relative)

    @sqlite_only
    def test_restore_rejects_future_schema_without_moving_current_data(self):
        self.init()
        future = self.root / 'future.db'
        with closing(sqlite3.connect(str(future))) as conn:
            conn.execute('CREATE TABLE schema_version(version INTEGER NOT NULL)')
            conn.execute('INSERT INTO schema_version VALUES (999)')
            conn.commit()
        archive_path = self.root / 'future.tar.gz'
        with tarfile.open(str(archive_path), 'w:gz') as archive:
            archive.add(str(future), arcname='ocr.db')
        result = self.command('restore', str(archive_path))
        self.assertEqual(result.returncode, 1)
        self.assertIn('版本', result.stderr)
        self.assertEqual(self.query('SELECT username FROM users')[0]['username'], 'rootadmin')
        self.assertFalse(list(self.root.glob('data.before-restore-*')))

    def test_check_checks_default_config_permissions(self):
        config = load_config(str(self.config), {})
        with patch.object(manage, 'load_config', return_value=config), \
                patch.object(manage, 'DEFAULT_PATH', self.config, create=True), \
                patch.object(manage.sys, 'platform', 'linux'), \
                patch('sys.stdout', new_callable=io.StringIO) as output:
            # Windows exposes this temporary file as world writable; Linux defaults
            # are 0644, which also violate the specified 0640 boundary.
            result = manage.main(['check'])
        self.assertEqual(result, 1)
        self.assertIn('配置文件权限', output.getvalue())

    def test_archive_rejects_windows_aliases_and_links(self):
        for name in ('images/CON', 'images/hello.', 'images/x /pic.png'):
            with self.subTest(name=name):
                path = self.root / 'alias.tar.gz'
                with tarfile.open(str(path), 'w:gz') as archive:
                    member = tarfile.TarInfo(name)
                    member.size = 1
                    archive.addfile(member, io.BytesIO(b'x'))
                    member = tarfile.TarInfo('ocr.db')
                    member.size = 1
                    archive.addfile(member, io.BytesIO(b'x'))
                with tarfile.open(str(path), 'r:gz') as archive, self.assertRaises(ValueError):
                    list(manage.safe_members(archive))


if __name__ == '__main__':
    unittest.main()
