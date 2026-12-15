"""契约修订 24：预置九类材料、类别编码、提交时固定识别策略、分类失败去向与对外接口编码。只连本机桩服务。"""
import base64
import json
import tempfile
import time
import unittest

import test_v2
from dbfixture import database
from test_backend import PNG
from test_models import upstream
from server.categories import Categories, PRESETS, map_name, suggested_prompt
from server.config import load_config
from server.ocr_client import ServiceError
from server.runtime_settings import RuntimeSettings


def reply(text):
    return dict(choices=[dict(message=dict(content=text), finish_reason='stop')])


class PresetTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = database(self, folder.name)
        self.addCleanup(self.db.close)
        self.settings = RuntimeSettings(self.db, load_config(environ={}))
        self.categories = Categories(self.settings)

    def test_seed_once_codes_layout_defaults_and_mapping(self):
        self.categories.save(dict(name='身份证件'))
        self.categories.save(dict(name='对公开户', layout_mode=True))
        self.categories.save(dict(name='合同协议', prompt='自定义'))
        self.categories.save(dict(name='杂项材料'))
        result = self.categories.seed_presets()
        self.assertEqual(sorted(m['name'] for m in result['mapped']), ['对公开户', '身份证件'])
        self.assertNotIn('合同协议', result['created'])
        rows = {r['name']: r for r in self.db.query('SELECT * FROM categories')}
        self.assertEqual({rows[name]['code'] for _, name, _, _ in PRESETS}, {code for code, _, _, _ in PRESETS})
        self.assertEqual(rows['合同协议']['prompt'], '自定义')  # 同名类别只补编码，不覆盖管理员配置
        # 2026-12-06 使用者拍板：新建的预置类别全部默认开启版面分析（合同协议是管理员原有类别，保持原设置）。
        self.assertEqual({n for _, n, _, _ in PRESETS if rows[n]['layout_mode']},
                         {n for _, n, _, _ in PRESETS} - {'合同协议'})
        self.assertEqual((rows['身份证件']['enabled'], rows['对公开户']['enabled'], rows['杂项材料']['enabled']), (0, 0, 1))
        order = [r['name'] for r in self.db.query('SELECT name FROM categories ORDER BY sort,id')]
        self.assertEqual(order, [n for _, n, _, _ in PRESETS] + ['杂项材料', '身份证件', '对公开户'])  # 停用的排最后
        self.assertIsNone(self.categories.seed_presets())  # 只执行一次：管理员删改后不再补建
        self.assertEqual(self.categories.fallback_name(), '其他材料')

    def test_mapping_and_prompts(self):
        self.assertEqual([map_name(n) for n in ('商业发票', '增值税发票', '企业流水', '营业执照', '借款合同', '开户申请', '年报', '杂项')],
                         ['trade_document', 'voucher', 'bank_statement', 'certificate', 'contract', 'business_form',
                          'general_document', None])
        self.assertIn('忠实原文', suggested_prompt('bank_statement'))
        self.assertEqual(suggested_prompt(None), '')
        self.assertEqual(self.categories.fallback_name(), '未分类')

    def test_code_validation_and_duplicates(self):
        for code in ('', 'A', '1abc', 'a' * 33, 'a b', 7):
            values = dict(name='x' + str(code)[:3], code=code)
            if code == '':
                self.assertIsNone(self.categories.save(values)['category']['code'])
                continue
            with self.assertRaises(ServiceError):
                self.categories.save(values)
        self.categories.save(dict(name='甲', code='alpha'))
        with self.assertRaises(ServiceError) as caught:
            self.categories.save(dict(name='乙', code='alpha'))
        self.assertEqual(caught.exception.code, 'DUPLICATE_CODE')
        with self.assertRaises(ServiceError):
            self.categories.save(dict(name='丙', layout_model_id=99))


class StrategyHTTPTest(unittest.TestCase):
    request = test_v2.V2Test.request
    login = test_v2.V2Test.login
    call = test_v2.V2Test.call
    get_document = test_v2.V2Test.get_document
    upload = test_v2.V2Test.upload

    def setUp(self):
        test_v2.V2Test.setUp(self)
        self.admin_cookie = self.login('admin')

    def adm(self, method, path, data=None, expect=200):
        status, body, _ = self.call(method, path, data, cookie=self.admin_cookie)
        self.assertEqual(status, expect, body)
        return body

    def settle(self, doc):
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            doc = self.get_document(doc)
            if doc['pages'][0]['status'] not in ('waiting', 'queued', 'recognizing'):
                return doc
            time.sleep(.03)
        self.fail(doc['pages'])

    def create(self, name, category):
        status, body, _ = self.call('POST', '/api/documents', dict(name=name, category=category, page_count=1))
        self.assertEqual(status, 200, body)
        return body['document']

    def test_submitted_documents_keep_their_strategy(self):
        with upstream(message=reply('甲模型')) as (url_a, calls_a), upstream(message=reply('乙模型')) as (url_b, calls_b):
            a = self.adm('POST', '/api/admin/models', dict(name='甲', protocol='openai', base_url=url_a, model='a'))['model']
            b = self.adm('POST', '/api/admin/models', dict(name='乙', protocol='openai', base_url=url_b, model='b'))['model']
            category = self.adm('POST', '/api/admin/categories', dict(name='银行流水', code='bank_statement',
                                                                      model_id=a['id'], prompt='甲提示'))['category']
            self.server.application.config.base.mock = False
            early = self.create('early.png', '银行流水')
            self.adm('PUT', '/api/admin/categories/{}'.format(category['id']), dict(model_id=b['id'], prompt='乙提示'))
            late = self.create('late.png', '银行流水')
            for doc in (early, late):
                self.upload(doc)
            self.assertEqual(self.settle(early)['pages'][0]['text'], '甲模型')
            self.assertEqual(self.settle(late)['pages'][0]['text'], '乙模型')
            prompt = calls_a[0][2]['messages'][0]['content']
            self.assertIn('甲提示', json.dumps(prompt, ensure_ascii=False))
            self.assertEqual((len(calls_a), len(calls_b)), (1, 1))

            # 所选模型被删除：明确报错，不换用其他模型。
            gone = self.create('gone.png', '银行流水')
            self.adm('PUT', '/api/admin/categories/{}'.format(category['id']), dict(model_id=None))
            self.adm('DELETE', '/api/admin/models/{}'.format(b['id']))
            self.upload(gone)
            page = self.settle(gone)['pages'][0]
            self.assertEqual((page['status'], page['error_code']), ('failed', 'MODEL_UNAVAILABLE'))
            self.assertEqual(len(calls_b), 1)

    def test_admin_can_pin_model_operators_follow_category(self):
        # 2026-12-10：只有管理员上传时可指定识别模型，指定后用该模型自带提示词，改类别也不变；经办人按类别。
        with upstream(message=reply('甲模型')) as (url_a, calls_a), upstream(message=reply('乙模型')) as (url_b, calls_b):
            a = self.adm('POST', '/api/admin/models', dict(name='甲', protocol='openai', base_url=url_a, model='a'))['model']
            b = self.adm('POST', '/api/admin/models', dict(name='乙', protocol='openai', base_url=url_b, model='b',
                                                           prompt='乙自带'))['model']
            self.adm('POST', '/api/admin/categories', dict(name='银行流水', model_id=a['id'], prompt='甲提示'))
            self.adm('POST', '/api/admin/categories', dict(name='合同协议', model_id=a['id']))
            self.server.application.config.base.mock = False
            body = dict(name='op.png', category='银行流水', page_count=1, model_id=b['id'])
            status, value, _ = self.call('POST', '/api/documents', body)
            self.assertEqual((status, value['error']['code']), (403, 'FORBIDDEN'))
            self.assertEqual(self.adm('POST', '/api/documents', dict(body, model_id=9999), 400)['error']['code'],
                             'BAD_REQUEST')
            self.cookie = self.admin_cookie
            doc = self.adm('POST', '/api/documents', dict(body, name='admin.png'))['document']
            doc = self.get_document(doc)
            self.adm('PUT', '/api/documents/{}'.format(doc['id']), dict(version=doc['version'], category='合同协议'))
            strategy = json.loads(self.server.db.one('SELECT strategy FROM documents WHERE id=?', (doc['id'],))['strategy'])
            self.assertEqual((strategy['category'], strategy['model_id'], strategy['prompt']), ('合同协议', b['id'], ''))
            self.upload(doc)
            self.assertEqual(self.settle(doc)['pages'][0]['text'], '乙模型')
            self.assertEqual((len(calls_a), len(calls_b)), (0, 1))
            self.assertIn('乙自带', json.dumps(calls_b[0][2]['messages'], ensure_ascii=False))

            # 分段重识别同样用指定的模型，不回到类别配置。
            page = self.get_document(doc)['pages'][0]
            image = 'data:image/png;base64,' + base64.b64encode(PNG).decode('ascii')
            status, value, _ = self.call('POST', '/api/documents/{}/pages/1/split'.format(doc['id']),
                                         dict(version=page['version'], strips=[image, image]))
            self.assertEqual(status, 200, value)
            self.assertEqual((len(calls_a), len(calls_b)), (0, 3))

    def test_admin_model_beats_category_default_layout_but_not_explicit_layout(self):
        # 2026-12-11：类别默认开复杂版面时，管理员指定的模型优先；上传时明确勾选复杂版面才走版面分析。
        layout = self.adm('POST', '/api/admin/models', dict(name='版面', protocol='paddlex_layout',
                                                            base_url='http://127.0.0.1:9/layout-parsing',
                                                            model='PaddleOCR-VL'))['model']
        qwen = self.adm('POST', '/api/admin/models', dict(name='千问', protocol='openai',
                                                          base_url='http://127.0.0.1:9/v1', model='qwen'))['model']
        self.adm('POST', '/api/admin/categories', dict(name='票据凭证', layout_mode=True, layout_model_id=layout['id']))
        self.cookie = self.admin_cookie

        def strategy(**extra):
            body = dict(name='票.png', category='票据凭证', page_count=1, **extra)
            doc = self.adm('POST', '/api/documents', body)['document']
            return json.loads(self.server.db.one('SELECT strategy FROM documents WHERE id=?', (doc['id'],))['strategy'])
        self.assertEqual(strategy()['layout'], True)
        pinned = strategy(model_id=qwen['id'])
        self.assertEqual((pinned['model_id'], pinned['layout'], pinned['layout_model_id']), (qwen['id'], False, -1))
        explicit = strategy(model_id=qwen['id'], layout=True)
        self.assertEqual((explicit['layout'], explicit['layout_model_id']), (True, layout['id']))

    def test_admin_listing_and_v1_category_code(self):
        self.adm('POST', '/api/admin/categories', dict(name='合同协议', code='contract', layout_mode=True))
        items = self.adm('GET', '/api/admin/categories')['items']
        self.assertEqual((items[0]['code'], items[0]['layout_model_id'], items[0]['layout_model_name']),
                         ('contract', None, None))
        self.assertIn('条款编号', items[0]['suggested_prompt'])
        public = self.call('GET', '/api/categories')[1]['items']
        self.assertEqual(public[0]['code'], 'contract')
        key = self.adm('POST', '/api/admin/api-clients', dict(name='系统甲'))['api_key']
        page = {'data': base64.b64encode(PNG).decode(), 'mime': 'image/png'}

        def v1(data):
            return self.request('POST', '/api/v1/jobs', data, csrf=False,
                                headers={'Authorization': 'Bearer ' + key})[:2]
        status, result = v1(dict(name='c.png', category_code='contract', pages=[page]))
        self.assertEqual(status, 200, result)
        self.assertEqual((result['job']['category'], result['job']['category_code']), ('合同协议', 'contract'))
        self.assertEqual(v1(dict(name='x.png', category_code='nope', pages=[page]))[0], 400)


if __name__ == '__main__':
    unittest.main()
