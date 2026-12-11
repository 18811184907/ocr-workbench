"""MySQL administration integration tests against disposable loopback databases."""
import io
import json
import os
from pathlib import Path
import socket
import sys
import tarfile
import tempfile
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch

from dbfixture import MYSQL, configure
from server import manage
from server.config import load_config
from server.db import Database


@unittest.skipUnless(MYSQL, 'Requires OCR_TEST_DB=mysql')
class MysqlManageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.config = load_config(environ={})
        self.config.data_dir = str(self.root / 'target')
        self.config.mock = True
        self.config = configure(self, self.config)
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            self.config.port = listener.getsockname()[1]
        self.db = Database.from_config(self.config)
        self.addCleanup(self.db.close)

    def cli(self, *args):
        with patch.object(manage, 'load_config', return_value=self.config):
            return manage.main(list(args))

    def image(self):
        path = Path(self.config.data_dir) / 'images/example.png'
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b'image')
        return path

    def test_check_and_missing_table(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(self.cli('check'), 0)
        self.assertIn('SELECT 1', output.getvalue())
        if self.config.mysql_password:
            self.assertNotIn(self.config.mysql_password, output.getvalue())
        self.assertEqual(self.cli('purge-now'), 0)
        self.db.execute('DROP TABLE model_profiles')
        self.assertEqual(self.cli('check'), 1)

    def test_check_does_not_recreate_schema_and_rejects_wrong_version(self):
        self.db.execute('UPDATE schema_version SET version=2')
        self.assertEqual(self.cli('check'), 1)
        self.assertEqual(self.db.one('SELECT version FROM schema_version')['version'], 2)
        self.db.execute('DROP TABLE schema_version')
        self.assertEqual(self.cli('check'), 1)
        self.assertFalse(self.db.query("SHOW TABLES LIKE 'schema_version'"))

    def test_check_connection_failure_hides_password(self):
        self.config.mysql_port = self.config.port
        output = io.StringIO()
        with patch('sys.stderr', output):
            self.assertEqual(self.cli('check'), 1)
        self.assertIn('MySQL', output.getvalue())
        if self.config.mysql_password:
            self.assertNotIn(self.config.mysql_password, output.getvalue())

    def test_failed_dump_still_archives_images_without_partial_sql(self):
        self.image()
        self.config.mysqldump_path = str(self.root / 'not-installed')
        self.assertEqual(self.cli('backup'), 1)
        archive = next((Path(self.config.data_dir) / 'backups').glob('*.tar.gz'))
        with tarfile.open(str(archive)) as packed:
            self.assertIn('images/example.png', packed.getnames())
            self.assertNotIn('mysql.sql', packed.getnames())

    def test_restore_images_only_archive_and_rejects_unsafe_paths(self):
        image = self.image()
        archive = self.root / 'images.tar.gz'
        with tarfile.open(str(archive), 'w:gz') as packed:
            packed.add(str(image.parent), arcname='images')
        self.assertEqual(self.cli('restore', str(archive)), 0)
        with tarfile.open(str(archive), 'w:gz') as packed:
            member = tarfile.TarInfo('images/../outside')
            member.size = 1
            packed.addfile(member, io.BytesIO(b'x'))
        self.assertEqual(self.cli('restore', str(archive)), 1)
        self.assertFalse((self.root / 'outside').exists())

        # A root restore into a new data directory must leave it traversable by
        # the service account, as well as assign ownership of the image files.
        self.config.data_dir = str(self.root / 'new-data')
        archive = self.root / 'images.tar.gz'
        with tarfile.open(str(archive), 'w:gz') as packed:
            member = tarfile.TarInfo('images/example.png')
            member.size = 1
            packed.addfile(member, io.BytesIO(b'x'))
        with patch.object(manage.os, 'geteuid', return_value=0, create=True), \
                patch.object(manage.os, 'chown', create=True) as chown, \
                patch.object(manage, 'service_owner', return_value=(123, 456)):
            self.assertEqual(self.cli('restore', str(archive)), 0)
        chown.assert_any_call(str(Path(self.config.data_dir)), 123, 456)

    def test_backup_without_dump_retains_images_and_keep(self):
        self.image()
        with patch.object(manage.shutil, 'which', return_value=None):
            self.assertEqual(self.cli('backup', '--keep', '1'), 1)
            self.assertEqual(self.cli('backup', '--keep', '1'), 1)
        archives = list((Path(self.config.data_dir) / 'backups').glob('*.tar.gz'))
        self.assertEqual(len(archives), 1)
        with tarfile.open(str(archives[0])) as archive:
            self.assertEqual(archive.extractfile('images/example.png').read(), b'image')
            self.assertNotIn('mysql.sql', archive.getnames())

    def test_dump_password_environment_and_restore_images_only(self):
        image = self.image()
        fake = self.root / 'fake_dump.py'
        fake.write_text('import os,sys\n'
                        'assert os.environ["MYSQL_PWD"] not in " ".join(sys.argv)\n'
                        'assert "--single-transaction" in sys.argv\n'
                        'assert "--routines=false" in sys.argv\n'
                        'assert "--set-gtid-purged=OFF" in sys.argv\n'
                        'print("-- test dump")\n', encoding='utf-8')
        self.config.mysql_password = self.config.mysql_password or 'test-password'
        self.config.mysqldump_path = str(fake)
        run = manage.subprocess.run
        def fake_launcher(command, **kwargs):
            self.assertEqual(command[0], str(fake))
            self.assertEqual(kwargs['env']['MYSQL_PWD'], self.config.mysql_password)
            return run([sys.executable] + command, **kwargs)
        with patch.object(manage.subprocess, 'run', side_effect=fake_launcher):
            self.assertEqual(self.cli('backup'), 0)
        archive = next((Path(self.config.data_dir) / 'backups').glob('*.tar.gz'))
        with tarfile.open(str(archive)) as packed:
            self.assertIn(b'test dump', packed.extractfile('mysql.sql').read())
        image.write_bytes(b'changed')
        sentinel = Path(self.config.data_dir) / 'sentinel'
        sentinel.write_bytes(b'keep')
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(self.cli('restore', str(archive)), 0)
        self.assertIn('数据库请由 DBA 用 mysql 客户端导入', output.getvalue())
        self.assertEqual(image.read_bytes(), b'image')
        self.assertTrue(sentinel.exists())
        self.assertEqual(self.db.one('SELECT COUNT(*) AS n FROM audit_log')['n'], 1)

    def source(self):
        source = self.root / 'source'
        db = Database(str(source))
        self.addCleanup(db.close)
        db.execute("INSERT INTO users(id,username,display_name,role,password_hash,created_at) VALUES(41,'test','测试','admin','hash','now')")
        db.execute("INSERT INTO sessions(token_hash,user_id) VALUES('token',41)")
        db.execute("INSERT INTO batches(id,user_id,status) VALUES(51,41,'closed')")
        db.execute("INSERT INTO documents(id,batch_id,user_id,name,page_count) VALUES(61,51,41,'材料',1)")
        db.execute("INSERT INTO pages(id,document_id,page_no,status,text,image_path) VALUES(71,61,1,'done','识别结果','images/example.png')")
        db.execute("INSERT INTO favorites VALUES(41,61,'now')")
        for number in range(501):
            db.execute("INSERT INTO audit_log(id,time,action) VALUES(?,'now','test')", (81 + number,))
        db.execute("INSERT INTO settings VALUES('max_tokens','1024')")
        db.execute("INSERT INTO model_profiles(id,name,protocol,base_url,model,prompt,max_tokens) VALUES(91,'测试模型','openai','http://127.0.0.1','test','OCR',1024)")
        (source / 'images').mkdir()
        (source / 'images/example.png').write_bytes(b'source')
        (source / 'images/new.png').write_bytes(b'new')
        return source, db

    def test_migration_preserves_all_rows_ids_and_next_insert(self):
        source, sqlite = self.source()
        from server.api_clients import ApiClients, add_usage
        client = ApiClients(sqlite).save(dict(name='迁移测试'))['item']
        add_usage(sqlite, client['id'], requests=3, failures=1)
        sqlite.execute("UPDATE documents SET api_client_id=?, external_id='migration' WHERE id=61", (client['id'],))
        sqlite.execute("UPDATE documents SET category_source='answered',category_status='routed', "
                       "classify_result='{}',classify_ms=105,user_note='测试说明' WHERE id=61")
        sqlite.execute("INSERT INTO category_feedback(id,document_id,candidates,question,answer,final,created_at) "
                       "VALUES(7,61,'[]','选定类别','合同','合同','now')")
        sqlite.execute('UPDATE pages SET regions=?',
                       (json.dumps([dict(bbox=[0, 0, 1, 1], start=0, end=4)]),))
        sqlite.execute("INSERT INTO users(id,username,display_name,role,password_hash,created_at) VALUES(0,'zero','Zero','operator','hash','now')")
        existing = self.image()
        self.assertEqual(self.cli('migrate-to-mysql', '--from', str(source)), 0)
        for table in ('users', 'sessions', 'batches', 'documents', 'pages', 'favorites',
                      'audit_log', 'settings', 'model_profiles', 'category_feedback', 'api_clients', 'api_usage'):
            columns = [row['name'] for row in sqlite.query('PRAGMA table_info(`' + table + '`)')]
            sql = 'SELECT ' + ','.join('`' + col + '`' for col in columns) + ' FROM `' + table + '`'
            self.assertEqual(sqlite.query(sql + ' ORDER BY 1'), self.db.query(sql + ' ORDER BY 1'), table)
        for table, sql in (
                ('users', "INSERT INTO users(username,display_name,role,password_hash,created_at) VALUES('next','Next','operator','h','now')"),
                ('batches', "INSERT INTO batches(user_id,status) VALUES(41,'closed')"),
                ('documents', "INSERT INTO documents(batch_id,user_id,name,page_count) VALUES(51,41,'Next',1)"),
                ('pages', "INSERT INTO pages(document_id,page_no,status) VALUES(61,2,'done')"),
                ('audit_log', "INSERT INTO audit_log(time,action) VALUES('now','next')"),
                ('category_feedback', "INSERT INTO category_feedback(document_id,answer) VALUES(61,'next')"),
                ('model_profiles', "INSERT INTO model_profiles(name,protocol,base_url,model,prompt,max_tokens) VALUES('next','openai','local','m','p',1)")):
            maximum = self.db.one('SELECT MAX(id) AS n FROM `' + table + '`')['n']
            self.assertEqual(self.db.execute(sql).lastrowid, maximum + 1)
        self.assertEqual(existing.read_bytes(), b'image')
        self.assertEqual((existing.parent / 'new.png').read_bytes(), b'new')
        self.assertFalse((Path(self.config.data_dir) / '.maintenance.lock').exists())

    def test_nonempty_target_and_running_service_rejected(self):
        source, _ = self.source()
        self.db.execute("INSERT INTO settings VALUES('x','y')")
        self.assertEqual(self.cli('migrate-to-mysql', '--from', str(source)), 1)
        self.assertEqual(self.db.one('SELECT COUNT(*) AS n FROM users')['n'], 0)
        self.db.execute('DELETE FROM settings')
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', self.config.port))
            listener.listen(1)
            self.assertEqual(self.cli('migrate-to-mysql', '--from', str(source)), 1)
        self.assertEqual(self.db.one('SELECT COUNT(*) AS n FROM users')['n'], 0)

    def test_migration_in_place_upgrades_v2_and_keeps_images(self):
        source, sqlite = self.source()
        sqlite.execute('DROP TABLE model_profiles')
        sqlite.execute('UPDATE schema_version SET version=2')
        # Version 2 has no model_label column; rebuild the empty page copy schema.
        sqlite.execute('ALTER TABLE pages RENAME TO old_pages')
        from server.db import SCHEMA
        sqlite.execute(next(sql for sql in SCHEMA if sql.startswith('CREATE TABLE pages(')))
        sqlite.execute('DROP TABLE old_pages')
        self.config.data_dir = str(source)
        self.assertEqual(self.cli('migrate-to-mysql', '--from', str(source)), 0)
        self.assertEqual(self.db.one('SELECT COUNT(*) AS n FROM users')['n'], 1)
        self.assertEqual((source / 'images/example.png').read_bytes(), b'source')
        self.assertEqual(sqlite.one('SELECT version FROM schema_version')['version'], 12)

    def test_migration_rejects_future_source_and_maintenance_lock(self):
        source, sqlite = self.source()
        sqlite.execute('UPDATE schema_version SET version=99')
        self.assertEqual(self.cli('migrate-to-mysql', '--from', str(source)), 1)
        self.assertEqual(self.db.one('SELECT COUNT(*) AS n FROM users')['n'], 0)
        sqlite.execute('UPDATE schema_version SET version=3')
        with manage.maintenance_lock(Path(self.config.data_dir)) as acquired:
            self.assertTrue(acquired)
            self.assertEqual(self.cli('migrate-to-mysql', '--from', str(source)), 1)
        self.assertEqual(self.db.one('SELECT COUNT(*) AS n FROM users')['n'], 0)


class MigrationConfigTest(unittest.TestCase):
    def test_requires_mysql_config(self):
        config = load_config(environ={})
        with patch.object(manage, 'load_config', return_value=config):
            self.assertEqual(manage.main(['migrate-to-mysql', '--from', 'absent']), 1)
