import tempfile
import unittest
from unittest.mock import patch

from dbfixture import database
from server.ocr_client import ServiceError


class ApiClientTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = database(self, folder.name)

    def test_tables_and_default_person(self):
        self.assertEqual(self.db.one('SELECT version FROM schema_version')['version'], 12)
        self.db.execute("INSERT INTO users(username,display_name,role,password_hash,created_at) "
                        "VALUES('alice','Alice','operator','!','today')")
        self.assertEqual(self.db.one('SELECT kind FROM users')['kind'], 'person')

    def test_rotate_disable_and_expire(self):
        from server.api_clients import ApiClients
        clients = ApiClients(self.db)
        created = clients.save(dict(name='测试系统'))
        client_id = created['item']['id']
        first = 'Bearer ' + created['api_key']
        second = 'Bearer ' + clients.rotate(client_id)['api_key']
        self.assertEqual(clients.authenticate(first)['id'], clients.authenticate(second)['id'])
        self.db.execute("UPDATE api_clients SET prev_key_expires_at='2000-01-01T00:00:00+00:00'")
        incorrect = second[:-1] + ('B' if second[-1] == 'A' else 'A')
        for invalid in (first, None, 'Bearer bad', second[:-2] + '!!', incorrect):
            with self.assertRaises(ServiceError) as error:
                clients.authenticate(invalid)
            self.assertEqual(error.exception.code, 'API_KEY_INVALID')
            self.assertEqual(getattr(error.exception, 'attributed_client', None),
                             {'id': client_id, 'name': '测试系统'} if invalid == first else None)
        clients.save(dict(enabled=False), client_id)
        with self.assertRaises(ServiceError) as error:
            clients.authenticate(second)
        self.assertEqual(error.exception.attributed_client['id'], client_id)
        clients.save(dict(enabled=True, expires_at='2000-01-01'), client_id)
        with self.assertRaises(ServiceError):
            clients.authenticate(second)
        public = str(clients.listing())
        self.assertNotIn('key_hash', public)
        self.assertNotIn(created['api_key'], public + str(self.db.query('SELECT * FROM audit_log')))

    def test_duplicate_name_rolls_back_owner_and_validation_preserves_settings(self):
        from server.api_clients import ApiClients
        clients = ApiClients(self.db)
        created = clients.save({'name': '系统A'})['item']
        with self.assertRaises(ServiceError) as duplicate:
            clients.save({'name': '系统A'})
        self.assertEqual(duplicate.exception.code, 'DUPLICATE_NAME')
        self.assertEqual(self.db.one('SELECT COUNT(*) n FROM users')['n'], 1)
        for field, value in [('name', ' '), ('rate_per_minute', True), ('rate_per_minute', 6001),
                             ('daily_pages', 0), ('max_inflight_pages', 129), ('expires_at', 'bad date'),
                             ('enabled', 1), ('allowed_ips', ',,')]:
            with self.subTest(field=field, value=value), self.assertRaises(ServiceError) as error:
                clients.save({field: value}, created['id'])
            self.assertEqual(error.exception.details, {'field': field})
        self.assertEqual(clients.listing()['items'], [created])
        clients.save({'name': '系统B'}, created['id'])
        self.assertEqual(self.db.one('SELECT display_name FROM users')['display_name'], '接口：系统B')

    def test_partially_migrated_schema_reopens_and_retains_usage(self):
        from server.api_clients import ApiClients, add_usage
        from server.db import IntegrityError
        created = ApiClients(self.db).save({'name': '系统A'})['item']
        add_usage(self.db, created['id'], requests=1)
        self.db.execute('DROP INDEX ix_document_external' + (' ON documents' if self.db.backend == 'mysql' else ''))
        self.db.execute('UPDATE schema_version SET version=6')
        self.db.migrate()
        self.db.migrate()
        self.assertEqual(ApiClients(self.db).listing()['items'][0]['requests'], 1)
        owner = self.db.one('SELECT user_id FROM api_clients')['user_id']
        batch = self.db.execute("INSERT INTO batches(user_id,status) VALUES(?,'closed')", (owner,)).lastrowid
        args = (batch, owner, created['id'], '重复流水号')
        sql = "INSERT INTO documents(batch_id,user_id,api_client_id,external_id,name,page_count) VALUES(?,?,?,?,'x',1)"
        self.db.execute(sql, args)
        with self.assertRaises(IntegrityError):
            self.db.execute(sql, args)

    def test_ip_rate_and_usage(self):
        from server.api_clients import ApiClients, add_usage, charge_pages
        clients = ApiClients(self.db)
        with self.assertRaises(ServiceError):
            clients.save(dict(name='x', allowed_ips='invalid'))
        item = clients.save(dict(name='x', allowed_ips='127.0.0.1,\n10.0.0.0/24',
                                 rate_per_minute=2, daily_pages=2))['item']
        with self.assertRaises(ServiceError) as error:
            clients.authorize(item, '10.1.0.1')
        self.assertEqual(error.exception.code, 'IP_NOT_ALLOWED')
        with patch('server.api_clients.time.monotonic', side_effect=[1, 10, 20, 64]):
            clients.authorize(item, '127.0.0.1')
            clients.authorize(item, '10.0.0.42')
            with self.assertRaises(ServiceError) as error:
                clients.authorize(item, '127.0.0.1')
            self.assertEqual(error.exception.retry_after, 41)
            clients.authorize(item, '127.0.0.1')
        charge_pages(self.db, item, 2)
        with self.assertRaises(ServiceError):
            charge_pages(self.db, item, 1)
        add_usage(self.db, item['id'], requests=3, failures=1)
        public = clients.listing()['items'][0]
        self.assertEqual([public[k] for k in ('requests', 'pages', 'failures')], [3, 2, 1])

    def test_service_accounts_are_invisible_to_password_login_and_admin(self):
        from types import SimpleNamespace
        from server.admin_api import AdminAPI
        from server.config import load_config
        from server.runtime_settings import RuntimeSettings
        from server.security import Security
        config = load_config(environ={})
        config.data_dir = str(self.db.data_dir)
        config = RuntimeSettings(self.db, config)
        app = SimpleNamespace(db=self.db, config=config, security=Security(self.db, config),
                              worker=SimpleNamespace(last_ok_at=None, last_error=None))
        admin = AdminAPI(app)
        actor, _ = app.security.create_user('tester', '测试', 'admin')
        created = admin.dispatch('POST', ['api-clients'], dict(name='系统'), {}, actor, '')['item']
        service = self.db.one("SELECT * FROM users WHERE kind='service'")
        self.assertEqual(service['username'], 'api-' + created['key_id'])
        for _ in range(6):
            with self.assertRaises(ServiceError) as error:
                app.security.login(service['username'], 'invalid')
            self.assertEqual((error.exception.status, error.exception.code), (401, 'BAD_CREDENTIALS'))
        self.assertEqual(len(admin.dispatch('GET', ['users'], {}, {}, actor, '')['items']), 1)
        self.assertEqual(admin.dispatch('GET', ['stats'], {}, {}, actor, '')['users'], 1)
        with self.assertRaises(ServiceError) as error:
            app.security.update_user(service['id'], dict(role='admin'))
        self.assertEqual(error.exception.status, 404)
