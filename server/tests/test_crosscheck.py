"""修订 27，交易数据全部自造。"""
import json
import unittest
from unittest.mock import patch

import test_model_concurrency
from server import checks
from server.categories import Categories
from server.config import load_config
from server.runtime_settings import RuntimeSettings
from server.model_profiles import ModelProfiles
from server.ocr_client import ServiceError


def page(text, n=1, status='done', compare=None):
    return dict(text=text, page_no=n, status=status, compare_text=compare)


class Rules(unittest.TestCase):
    def codes(self, *pages, bank=True):
        return [[w['code'] for w in group] for group in checks.evaluate(pages, bank)]

    def test_one_field_per_line_rows(self):
        # 2026-12-16 实测：备用模型偶尔把一笔交易拆成一字段一行。
        text = ('本页支出笔数：1\n本页收入笔数：1\n'
                '20240501 113000\n123456789\n转入\n10.00\n110.00\n500001\nIBPS\n附言 某某\n'
                '20240502\n223456789\n短信费\n-2.00\n108.00\n500002\nBTCH\n'
                '20240503 090000 323456789 转入 1.00 109.00 500001 IBPS')
        rows = list(checks.transactions(text))
        self.assertEqual([(r[0], str(r[2]), str(r[3])) for r in rows],
                         [('20240501', '10.00', '110.00'), ('20240502', '-2.00', '108.00'),
                          ('20240503', '1.00', '109.00')])
        self.assertEqual(self.codes(page(text)), [['check_count']])

    def test_zero_amount_row_counts_on_either_side(self):
        text = ('本页收入笔数：2\n本页支出笔数：0\n收入算数合计：5.00\n'
                '| 20240501 | 1 | 结息 | 5.00 | 105.00 |\n| 20240501 | 1 | 利息税 | 0.00 | 105.00 |')
        self.assertEqual(self.codes(page(text)), [[]])
        self.assertEqual(self.codes(page(text.replace('收入笔数：2', '收入笔数：3'))), [['check_count']])

    def test_formats_and_chain(self):
        a = page('|日期|时间|摘要|其他|本次余额|交易金额|\n|20240501|113000|存入|3.50|80.00|5.00|')
        b = page('<table><tr><td>20240502</td><td>120000</td><td>2.00</td><td>82.00</td></tr>'
                 '<tr><td colspan="4">附言 1.00 2.00</td></tr></table>', 2)
        c = page('| 20240503 | 123454321 | 短信费 | -3.00 | 79.00 |\n20240504 132400 转入 1.00 81.00', 3)
        self.assertEqual(self.codes(a, b, c), [[], [], ['check_balance']])
        b['text'] = b['text'].replace('82.00', '83.00')
        self.assertEqual(self.codes(a, b, c), [[], ['check_balance'], ['check_balance'] * 2])
        b['status'] = 'truncated'
        self.assertEqual(self.codes(a, b, c)[2], ['check_balance'])
        c['text'] = c['text'].replace('81.00', '80.00')
        self.assertEqual(self.codes(a, page('', 2), c), [[], [], []])

    def test_totals_dates_characters(self):
        p = page('本页支出笔数：2 本页收入笔数 0 二页支出算数合计 12.00 收入算数合计 4.00\n'
                 '20240431 120000 ת֧ -1.00 10.00\n2024029 +2.00 12.00\n40501 -1.00 11.00\n'
                 '20240502 251200 -1.00 10.00')
        self.assertCountEqual(self.codes(p)[0], ['check_char'] + ['check_date'] * 3 +
                              ['check_count', 'check_sum'] * 2)
        dates = [w['detail'] for w in checks.evaluate([p], True)[0] if w['code'] == 'check_date']
        self.assertCountEqual(dates, [['20240431 120000'], ['2024029', '40501'], ['20240502 251200']])
        self.assertEqual(self.codes(p, bank=False), [['check_char']])
        self.assertEqual(self.codes(page('中文 ABC €￥±％。⑴✓，！')), [[]])

    def test_matching_totals_and_html_header(self):
        p = page('本页支出笔数 1 本页收入笔数 1 本页支出算数合计 5.00 收入算数合计 10.00\n'
                 '<table><tr><th>日期</th><th>其他</th><th>交易金额</th><th>本次余额</th></tr>'
                 '<tr><td>20240229</td><td>0.00</td><td>10.00</td><td>1,010.00</td></tr>'
                 '<tr><td>20240301</td><td>0.00</td><td>-5.00</td><td>1,005.00</td></tr></table>')
        self.assertEqual(self.codes(p), [[]])
        self.assertEqual(self.codes(page('甲�\n乙\ue123\n丙ع'), bank=False), [['check_char'] * 3])

    def test_numbers(self):
        p = page('2024/01/01 123456 5.50 7890', compare='2024/01/01 123457 5.50')
        self.assertEqual(self.codes(p, bank=False), [['check_compare'] * 2])
        p['text'] = p['compare_text']
        self.assertEqual(self.codes(p), [[]])


class ExtraModels(unittest.TestCase):
    def setUp(self):
        test_model_concurrency.ModelConcurrencyTests.setUp(self)
        self.settings = self.worker.config = RuntimeSettings(self.db, load_config(environ={}))
        self.settings.base.mock = False
        self.models = ModelProfiles(self.settings)
        self.other = self.models.save(dict(name='备用', protocol='openai', base_url='http://localhost',
                                           model='second', max_concurrency=1))['model']['id']
        self.settings.base.loop_fallback_model_id = self.other

    def run_page(self, first, second=None):
        self.db.execute("UPDATE pages SET status='queued' WHERE id=1")
        calls = []

        def recognize(data, size, config, mock):
            calls.append((config.active_model_id, dict(self.worker.model_slots.used)))
            if len(calls) == 1:
                return '原文', first, {}
            if isinstance(second, Exception):
                raise second
            return '备用 4321', second, {}

        with patch('server.queue_worker.recognize', recognize):
            self.worker.process(1)
        self.assertFalse(self.worker.model_slots.used)
        return self.db.one('SELECT * FROM pages WHERE id=1'), calls

    def test_rescue(self):
        for finish in ('repetition', 'length_repetition'):
            row, calls = self.run_page(finish, 'stop')
            self.assertEqual((row['model_text'], row['finish_reason'], row['status']), ('备用 4321', 'loop_fallback', 'done'))
            self.assertIn('原模型重复循环，已改用备用模型', row['model_label'])
            self.assertEqual(calls[1], (self.other, {self.other: 1}))
            for bad in ('length', RuntimeError()):
                row, calls = self.run_page(finish, bad)
                self.assertEqual(len(calls), 2)
                self.assertEqual((row['model_text'], row['finish_reason'], row['status']), ('原文', finish, 'truncated'))

    def test_layout_masked_rescue_and_comparison(self):
        layout = self.models.save(dict(name='版面', protocol='paddlex_layout', base_url='http://localhost',
                                       model='layout'))['model']['id']
        strategy = dict(model_id=0, layout=True, layout_model_id=layout, compare_model_id=0)
        self.db.execute('UPDATE documents SET strategy=? WHERE id=1', (json.dumps(strategy),))
        images = []

        def prepare(raw, mime, **options):
            options['fallback']['masked'] = (b'masked', mime)
            return raw, mime, None, [[0, 0, 1, 1]]

        def recognize(data, size, config, mock):
            images.append(data['image'])
            if len(images) == 1:
                return '原文', 'repetition', {}
            return 'QRCODE 3456', 'stop', {}

        with patch('server.queue_worker.qr_codes.prepare', prepare), patch('server.queue_worker.recognize', recognize):
            self.worker.process(1)
        row = self.db.one('SELECT * FROM pages WHERE id=1')
        self.assertEqual(len(images), 3)
        self.assertNotEqual(images[0], images[1])
        self.assertEqual(images[1], images[2])
        self.assertIn('（二维码）', row['text'])
        self.assertEqual(row['text'], row['compare_text'])
        self.assertEqual(row['finish_reason'], 'loop_fallback')
        from server.documents import Documents
        warnings = Documents(self.db, self.worker).page_detail(row)['warnings']
        self.assertEqual([w['code'] for w in warnings], ['loop_fallback'])
        self.assertIsNone(row['regions'])
        with self.assertRaises(ServiceError):
            Categories(self.settings).save(dict(name='无效', compare_model_id=layout))

    def test_invalid(self):
        layout = self.models.save(dict(name='版面', protocol='paddlex_layout', base_url='http://localhost',
                                       model='layout'))['model']['id']
        for value in (-1, 0, layout, 999):
            self.settings.base.loop_fallback_model_id = value
            row, calls = self.run_page('repetition', 'stop')
            self.assertEqual((len(calls), row['finish_reason']), (1, 'repetition'))

    def test_single_page_edit_and_switch(self):
        from server.documents import Documents
        docs = Documents(self.db, self.worker)
        self.db.execute('UPDATE documents SET strategy=? WHERE id=1', (json.dumps(dict(code='bank_statement')),))
        self.db.execute("UPDATE pages SET status='done',text='20240511 1.00 50.00' WHERE id=1")
        row = self.db.one('SELECT * FROM pages WHERE id=2')
        row.update(status='done', text='20240512 转入 1.00 54.00 ת֧')
        codes = lambda: [w['code'] for w in docs.page_detail(row)['warnings']]
        self.assertCountEqual(codes(), ['check_balance', 'check_char'])
        self.settings.base.statement_check = False
        self.assertEqual(codes(), ['check_char'])
        self.settings.base.statement_check = True
        row['text'] = '20240512 转入 1.00 51.00'
        self.assertEqual(codes(), [])
        row['text'] = '20240512 转入 1.00 54.00 ת֧'
        self.db.execute('UPDATE documents SET strategy=? WHERE id=1', (json.dumps(dict(code='other')),))
        self.assertEqual(codes(), ['check_char'])

    def test_compare_strategy(self):
        cats = Categories(self.settings)
        cat = cats.save(dict(name='测试', code='bank_statement', compare_model_id=self.other))['category']
        self.assertEqual(cats.listing()['items'][0]['compare_model_id'], self.other)
        strategy = cats.strategy('测试')
        cats.save(dict(compare_model_id=None), cat['id'])
        self.db.execute('UPDATE documents SET strategy=? WHERE id=1', (json.dumps(strategy),))
        row, calls = self.run_page('stop', 'stop')
        self.assertEqual(row['compare_text'], '备用 4321')
        self.assertIn('备用', row['compare_label'])
        row, calls = self.run_page('stop', ServiceError('FAIL', '失败', 500))
        self.assertEqual(len(calls), 2)
        self.assertEqual((row['status'], row['compare_text'], row['compare_label']), ('done', None, None))
        row, calls = self.run_page('repetition', 'stop')
        self.assertEqual(len(calls), 2)
        self.assertIsNone(row['compare_text'])
