"""Per-test local database provisioning. Never connects to non-loopback hosts."""
import os
from pathlib import Path
import secrets
import unittest

from server.config import load_config
from server.db import Database, MysqlDialect

MYSQL = os.environ.get('OCR_TEST_DB') == 'mysql'
sqlite_only = unittest.skipIf(MYSQL, 'SQLite file/migration behavior; not applicable to MySQL')


def configure(case, config):
    if not MYSQL:
        return config
    databases = getattr(case, '_test_databases', None)
    if databases is None:
        databases = case._test_databases = {}
    path = str(Path(config.data_dir).resolve())
    if path not in databases:
        host = os.environ.get('OCR_TEST_MYSQL_HOST', '127.0.0.1')
        if host not in ('127.0.0.1', 'localhost', '::1'):
            raise ValueError('Test MySQL must be loopback')
        name = 'ocr_t_' + secrets.token_hex(12)
        options = dict(db_backend='mysql', mysql_host=host,
                       mysql_port=int(os.environ.get('OCR_TEST_MYSQL_PORT', '3306')),
                       mysql_user=os.environ.get('OCR_TEST_MYSQL_USER', ''),
                       mysql_password=os.environ.get('OCR_TEST_MYSQL_PASSWORD', ''),
                       mysql_database=name)
        admin_config = load_config(environ={})
        vars(admin_config).update(options)
        dialect = MysqlDialect(admin_config)
        dialect.options['database'] = None
        admin = dialect.connect(None)
        try:
            with admin.cursor() as cursor:
                cursor.execute('CREATE DATABASE `' + name + '` CHARACTER SET utf8mb4')
        except BaseException:
            admin.close()
            raise
        def cleanup():
            try:
                admin.ping(reconnect=True)
                with admin.cursor() as cursor:
                    cursor.execute('DROP DATABASE `' + name + '`')
            finally:
                admin.close()
        case.addCleanup(cleanup)
        databases[path] = options
    vars(config).update(databases[path])
    return config


def database(case, data_dir):
    config = load_config(environ={})
    config.data_dir = str(data_dir)
    db = Database.from_config(configure(case, config))
    case.addCleanup(db.close)
    return db
