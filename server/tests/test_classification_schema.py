"""Classification schema migrations and runtime settings."""
import tempfile
import unittest
from contextlib import closing

from dbfixture import database
from server.config import load_config
from server.runtime_settings import RuntimeSettings
from server.ocr_client import ServiceError
from server import manage
from server.db import SCHEMA, MYSQL_SCHEMA


class ClassificationSchemaTests(unittest.TestCase):
    def test_classification_settings(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = database(self, folder.name)
        settings = RuntimeSettings(self.db, load_config(environ={}))
        defaults = {item['key']: item['value'] for item in settings.items()
                    if item['group'] == 'classify'}
        self.assertEqual(defaults, dict(classify_enabled=True, classify_model_id=-1,
                                        classify_threshold=80, classify_option_min=10,
                                        classify_timeout=15, classify_await_minutes=1))
        for key, low, high in [('classify_threshold', 50, 99), ('classify_option_min', 0, 50),
                               ('classify_timeout', 5, 120), ('classify_await_minutes', 0, 1440)]:
            for value in (low, high):
                settings.update({key: value})
                self.assertEqual(getattr(settings, key), value)
            for value in (low - 1, high + 1, True):
                with self.assertRaises(ServiceError):
                    settings.update({key: value})
        for key, value in [('classify_enabled', 1), ('classify_model_id', -2), ('classify_model_id', 7913)]:
            with self.assertRaises(ServiceError):
                settings.update({key: value})
        settings.update({'classify_enabled': False, 'classify_model_id': 0})
        self.assertFalse(settings.snapshot().classify_enabled)
        self.assertEqual(settings.snapshot().classify_model_id, 0)
        with self.assertRaises(ValueError):
            load_config(environ={'OCR_CLASSIFY_THRESHOLD': '101'})

    def test_classification_upgrade_after_partial_ddl(self):
        with tempfile.TemporaryDirectory() as folder, closing(database(self, folder)) as db:
            # Rebuild an isolated v5 documents table, with one v6 column already applied.
            schema = MYSQL_SCHEMA if db.backend == 'mysql' else SCHEMA
            for table in ('category_feedback', 'favorites', 'pages', 'documents'):
                db.execute('DROP TABLE IF EXISTS ' + table)
            db.execute(next(sql for sql in schema if sql.startswith('CREATE TABLE documents(')))
            db.execute(next(sql for sql in schema if sql.startswith('CREATE TABLE pages(')))
            db.execute('ALTER TABLE pages ADD COLUMN compare_text MEDIUMTEXT NULL')
            db.execute('ALTER TABLE documents ADD COLUMN category_source TEXT')
            db.execute("INSERT INTO users(id,username,display_name,role,password_hash,created_at) VALUES(1,'m','M','operator','u','now')")
            db.execute("INSERT INTO batches(id,user_id,status) VALUES(1,1,'closed')")
            db.execute("INSERT INTO documents(id,batch_id,user_id,name,category,page_count) VALUES(1,1,1,'m','合同',1)")
            db.execute('UPDATE schema_version SET version=5')
            db.migrate()
            db.migrate()
            self.assertEqual(db.one('SELECT version FROM schema_version')['version'], 13)
            self.assertTrue({'compare_text', 'compare_label'} <= db._columns('pages'))
            self.assertIn('compare_model_id', db._columns('categories'))
            old = db.one('SELECT category,category_source,category_status,classify_result,classify_ms,user_note FROM documents')
            self.assertEqual(old.pop('category'), '合同')
            self.assertTrue(all(value is None for value in old.values()))
            db.execute("INSERT INTO category_feedback(document_id,candidates,question,answer,final,created_at) "
                       "VALUES(1,'[]','选择类别','合同','合同','now')")
            self.assertEqual(db.one('SELECT final FROM category_feedback')['final'], '合同')
            self.assertIn('category_feedback', manage.TABLES)
