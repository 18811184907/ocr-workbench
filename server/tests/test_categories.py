"""Revision 16 material categories: admin CRUD and per-category model routing."""
from dbfixture import database
import json
import tempfile
import time
import unittest

from server.categories import Categories, validate
from server.config import load_config
from server.model_profiles import ModelProfiles
from server.ocr_client import ServiceError
from server.runtime_settings import RuntimeSettings
from test_models import upstream
import test_v2


class CategoryUnitTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = database(self, folder.name)
        self.addCleanup(self.db.close)
        self.settings = RuntimeSettings(self.db, load_config(environ={}))
        self.categories = Categories(self.settings)
        self.profiles = ModelProfiles(self.settings)

    def test_validation_boundaries(self):
        for values in ({}, {'name': ''}, {'name': ' '}, {'name': 'a' * 51}, {'name': '未分类'},
                       {'name': '智能识别'}, {'name': 'a', 'model_id': -1}, {'name': 'a', 'model_id': '1'},
                       {'name': 'a', 'enabled': 1}, {'name': 'a', 'sort': 1.5}, {'name': 'a', 'other': 1},
                       {'name': 'a', 'description': 'x' * 2001}, {'name': 'a\x00'}, []):
            with self.assertRaises(ServiceError, msg=values):
                validate(values, True)
        self.assertEqual(validate({'name': ' 合同 ', 'description': '第一行\n第二行'}, True)['name'], '合同')
        validate({'enabled': False}, False)

    def test_crud_listing_and_duplicate(self):
        one = self.categories.save({'name': '对公开户', 'description': '开户申请书', 'sort': 2})['category']
        two = self.categories.save({'name': '合同', 'sort': 1, 'enabled': False})['category']
        self.assertEqual([c['name'] for c in self.categories.listing()['items']], ['合同', '对公开户'])
        self.assertEqual([c['name'] for c in self.categories.listing(True)['items']], ['对公开户'])
        self.assertEqual(set(self.categories.listing(True)['items'][0]), {'id', 'name', 'description', 'layout_mode', 'code'})
        with self.assertRaises(ServiceError) as raised:
            self.categories.save({'name': '对公开户'})
        self.assertEqual(raised.exception.code, 'DUPLICATE_NAME')
        updated = self.categories.save({'enabled': True}, two['id'])['category']
        self.assertTrue(updated['enabled'])
        self.categories.delete(one['id'])
        with self.assertRaises(ServiceError):
            self.categories.get(one['id'])
        with self.assertRaises(ServiceError):
            self.categories.save({'name': 'x', 'model_id': 999})

    def test_route_uses_category_model_and_prompt_then_falls_back(self):
        profile = self.profiles.save(dict(name='证件', protocol='openai', base_url='http://ocr/v1', model='idcard'))['model']
        self.categories.save({'name': '身份证件', 'model_id': profile['id'], 'prompt': '只转写证件文字'})
        self.categories.save({'name': '合同'})
        routed = self.categories.route('身份证件')
        self.assertEqual((routed.model, routed.prompt, routed.active_model_id), ('idcard', '只转写证件文字', profile['id']))
        active = self.settings.snapshot()
        for name in ('合同', '未分类', None, '不存在'):
            config = self.categories.route(name)
            self.assertEqual((config.active_model_id, config.prompt), (active.active_model_id, active.prompt))
        category = self.categories.listing()['items'][0]
        self.categories.save({'enabled': False}, category['id'])
        self.assertEqual(self.categories.route('身份证件').active_model_id, active.active_model_id)
        self.categories.save({'enabled': True}, category['id'])
        self.profiles.delete(profile['id'])
        self.assertIsNone(self.categories.get(category['id'])['model_id'])
        self.assertEqual(self.categories.route('身份证件').prompt, '只转写证件文字')


class CategoryHTTPTest(unittest.TestCase):
    setUp = test_v2.V2Test.setUp
    request = test_v2.V2Test.request
    login = test_v2.V2Test.login
    call = test_v2.V2Test.call
    get_document = test_v2.V2Test.get_document
    wait_document = test_v2.V2Test.wait_document
    upload = test_v2.V2Test.upload

    def admin_call(self, method, path, data=None):
        if not hasattr(self, 'admin_cookie'):
            self.admin_cookie = self.login('admin')
        return self.call(method, path, data, cookie=self.admin_cookie)

    def test_routes_permissions_and_audit(self):
        self.assertEqual(self.call('GET', '/api/admin/categories')[0], 403)
        status, body, _ = self.admin_call('POST', '/api/admin/categories', {'name': '合同', 'description': '借款合同'})
        self.assertEqual(status, 200, body)
        category = body['category']
        self.assertIsNone(category['model_name'] if 'model_name' in category else None)
        self.assertEqual(self.admin_call('PUT', '/api/admin/categories/' + str(category['id']), {'sort': 3})[0], 200)
        self.assertEqual(self.admin_call('PUT', '/api/admin/categories/999', {'sort': 3})[0], 404)
        self.assertEqual(self.admin_call('POST', '/api/admin/categories', {'name': '合同'})[0], 409)
        status, body, _ = self.call('GET', '/api/categories')
        self.assertEqual((status, [c['name'] for c in body['items']]), (200, ['合同']))
        self.assertEqual(self.admin_call('DELETE', '/api/admin/categories/' + str(category['id']))[0], 200)
        events = self.admin_call('GET', '/api/admin/audit?page_size=50')[1]
        self.assertTrue({'category_create', 'category_update', 'category_delete'} <= {e['action'] for e in events['items']})

    def test_document_category_routes_to_its_model(self):
        with upstream(message=dict(choices=[dict(message=dict(content='routed'), finish_reason='stop')])) as (url, calls):
            status, body, _ = self.admin_call('POST', '/api/admin/models',
                                         dict(name='Card', protocol='openai', base_url=url, model='card'))
            self.assertEqual(status, 200, body)
            status, body, _ = self.admin_call('POST', '/api/admin/categories',
                                         {'name': '身份证件', 'model_id': body['model']['id'], 'prompt': '证件提示词'})
            self.assertEqual(status, 200, body)
            self.server.application.config.base.mock = False
            status, value, _ = self.call('POST', '/api/documents', {'name': 'id.png', 'page_count': 1, 'category': '身份证件'})
            self.assertEqual(status, 200, value)
            document = value['document']
            self.upload(document, 1)
            detail = self.wait_document(document)
            self.assertEqual(detail['pages'][0]['text'], 'routed')
            self.assertEqual(detail['pages'][0]['model_label'], 'Card · card')
            self.assertEqual(len(calls), 1)
            self.assertIn('证件提示词', json.dumps(calls[0][2], ensure_ascii=False))


if __name__ == '__main__':
    unittest.main()
