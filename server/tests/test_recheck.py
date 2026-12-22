"""契约修订 30：局部复核、项目归一、构成勾稽与重复项提示。只使用虚构报表和本地替身。"""
import io
import json
import unittest
from decimal import Decimal
from unittest.mock import patch

import test_model_concurrency
from test_table_retry import reply, sheet
from server import checks, pdf_render, recheck
from server.config import load_config
from server.model_profiles import ModelProfiles
from server.runtime_settings import RuntimeSettings

NAMES = ('流动资产合计', '非流动资产合计', '资产总计', '负债和所有者权益总计')
ROWS = {'流动资产合计': '1|60.00|50.00', '非流动资产合计': '2|40.00|40.00', '资产总计': '3|100.00|90.00',
        '负债和所有者权益总计': '8|100.00|90.00'}


def grounding(names=NAMES):
    return json.dumps([dict(item=name, bbox_2d=[100, 100 + i * 50, 900, 130 + i * 50]) for i, name in enumerate(names)],
                      ensure_ascii=False)


def fake_model(rows):
    calls = []

    def call(prompt, image, max_tokens):
        calls.append(prompt)
        if 'bbox_2d' in prompt:
            return grounding()
        name = prompt.split('“', 1)[1].split('”', 1)[0]
        return '项目|行次|本期金额|上期金额\n{}|{}'.format(name, rows.get(name, '无'))
    return call, calls


@patch('server.recheck.pdf_render.upright_jpeg', lambda raw, angle=None: (b'page', 1000, 1000))
@patch('server.recheck.pdf_render.band_jpeg', lambda raw, angle, box, band=.06, scale=2: b'band')
class Run(unittest.TestCase):
    def test_corrects_minimal_change_and_shifts_regions(self):
        text = sheet('99.00')
        start = text.index('99.00')
        regions = [dict(bbox=[0, 0, 1, 1], start=0, end=start), dict(bbox=[0, 0, 1, 1], start=start + 6, end=len(text))]
        call, calls = fake_model(ROWS)
        new, moved, record = recheck.run(text, regions, b'raw', None, call)
        self.assertEqual(record['result'], 'corrected')
        self.assertEqual(record['applied'], [dict(item='资产总计', col=0, period='期末', before='99.00', after='100.00')])
        self.assertIn('资产总计 100.00 90.00', new)
        self.assertEqual(checks.financial_score(new)['failed'], 0)
        self.assertEqual(moved[1]['start'], start + 7)
        self.assertEqual(regions[1]['start'], start + 6)  # 原定位不被改动
        self.assertEqual(len(calls), 1 + len(NAMES))

    def test_rereads_agree_with_original(self):
        call, _ = fake_model(dict(ROWS, 资产总计='3|99.00|90.00'))
        text, _, record = recheck.run(sheet('99.00'), None, b'raw', None, call)
        self.assertEqual((record['result'], text), ('unchanged', sheet('99.00')))

    def test_reread_that_does_not_balance_is_rejected(self):
        call, _ = fake_model(dict(ROWS, 资产总计='3|98.00|90.00'))
        text, _, record = recheck.run(sheet('99.00'), None, b'raw', None, call)
        self.assertEqual((record['result'], text), ('unresolved', sheet('99.00')))

    def test_unlocated_or_wrong_row_is_not_used(self):
        def call(prompt, image, max_tokens):
            return '无法定位' if 'bbox_2d' in prompt else '盈余公积|143|1.00|1.00'
        text, _, record = recheck.run(sheet('99.00'), None, b'raw', None, call)
        self.assertEqual(record['result'], 'failed')
        call, _ = fake_model({})
        self.assertEqual(recheck.run(sheet('99.00'), None, b'raw', None, call)[2]['result'], 'unchanged')

    def test_nothing_to_check(self):
        call, calls = fake_model(ROWS)
        self.assertEqual(recheck.run(sheet(), None, b'raw', None, call)[2]['result'], 'failed')
        self.assertEqual(calls, [])


class Parsing(unittest.TestCase):
    def test_parse_row(self):
        self.assertEqual(recheck.parse_row('| 盈余公积 | 143 | 2,835,595.02 | - |', '盈余公积'),
                         (143, [Decimal('2835595.02'), Decimal(0)]))
        self.assertIsNone(recheck.parse_row('资本公积|138|1.00|2.00', '盈余公积'))
        self.assertIsNone(recheck.parse_row('无', '盈余公积'))

    def test_names_rows_and_replace(self):
        text = ('| 所有者权益（或股东权益）合计 | 153 | 419,042,339.91 | - |\n'
                '实 收 资 本（或股本）净额 75,000,000.00 75,000,000.00\n股本 1.00')
        rows = list(checks.financial_rows(text))
        self.assertEqual([(r['name'], r['row']) for r in rows],
                         [('所有者权益合计', 153), ('实收资本', None), ('实收资本', None)])
        for entry in rows:
            for value, (start, end) in zip(entry['values'], entry['spans']):
                if value:
                    self.assertEqual(Decimal(text[start:end].replace(',', '')), value)
        new = checks.replace_value(text, '所有者权益合计', 0, Decimal('419044339.91'), row=153)[0]
        self.assertIn('| 419,044,339.91 |', new)
        self.assertTrue(checks.replace_value(text, '实收资本', 1, Decimal(2))[0].endswith('75,000,000.00 2.00\n股本 1.00'))
        self.assertIsNone(checks.replace_value(text, '盈余公积', 0, Decimal(1)))

    def test_bold_cells(self):
        text = '| **流动资产合计** | **28** | **553,869,833.99** | - |'
        entry, = checks.financial_rows(text)
        self.assertEqual((entry['name'], entry['row'], entry['values'][0]), ('流动资产合计', 28, Decimal('553869833.99')))
        new = checks.replace_value(text, '流动资产合计', 0, Decimal('553869834.99'))[0]
        self.assertEqual(new, '| **流动资产合计** | **28** | **553,869,834.99** | - |')

    def test_equity_rule_and_duplicates(self):
        lines = ['资产负债表', '实收资本（或股本） 75.00 75.00', '资本公积 333.00 197.00', '盈余公积 2.83 2.83',
                 '未分配利润 8.00 3.00', '减：库存股 1.00 -', '所有者权益（或股东权益）合计 417.83 277.83']
        score = checks.financial_score('\n'.join(lines))
        self.assertEqual((score['executed'], score['failed']), (2, 0))
        wrong = '\n'.join(lines).replace('2.83 2.83', '2.85 2.83')
        self.assertEqual(checks.financial_score(wrong)['failed'], 1)
        warnings = checks.evaluate([dict(page_no=4, status='done', text=wrong + '\n| 盈余公积 | 66 | 9.00 | 9.00 |')],
                                   False, True)[0]
        self.assertIn('check_duplicate', [w['code'] for w in warnings])
        self.assertIn('「盈余公积」出现 2 次且金额不同（行次 66）', ''.join(w['message'] for w in warnings))


class Worker(unittest.TestCase):
    def setUp(self):
        test_model_concurrency.ModelConcurrencyTests.setUp(self)
        self.settings = self.worker.config = RuntimeSettings(self.db, load_config(environ={}))
        models = ModelProfiles(self.settings)
        save = lambda protocol: models.save(dict(name=protocol, protocol=protocol, base_url='http://localhost',
                                                 model=protocol))['model']['id']
        self.layout, self.vision = save('paddlex_layout'), save('openai')
        self.settings.base.recheck_model_id = self.vision
        strategy = dict(code='financial_statement', model_id=0, layout=True, layout_model_id=self.layout)
        self.db.execute('UPDATE documents SET strategy=? WHERE id=1', (json.dumps(strategy),))

    def run_page(self, first):
        call, _ = fake_model(ROWS)
        replies, self.calls = [first], []

        def respond(request, *args, **kwargs):
            body = json.loads(request.data.decode())
            self.calls.append(dict(self.worker.model_slots.used))
            if 'file' in body:
                value = replies.pop(0)
            else:
                prompt = next(part['text'] for message in body['messages'] for part in message['content']
                              if isinstance(part, dict) and part.get('type') == 'text')
                value = dict(choices=[dict(message=dict(content=call(prompt, b'', 0)), finish_reason='stop')])
            return io.BytesIO(json.dumps(value).encode())
        self.db.execute("UPDATE pages SET status='queued',model_text=NULL,text=NULL WHERE id=1")
        with patch('server.ocr_client.build_opener') as opener, \
                patch('server.recheck.pdf_render.upright_jpeg', lambda raw, angle=None: (b'page', 10, 10)), \
                patch('server.recheck.pdf_render.band_jpeg', lambda *a, **k: b'band'):
            opener.return_value.open.side_effect = respond
            self.worker.process(1)
        self.assertFalse(self.worker.model_slots.used)
        row = self.db.one('SELECT * FROM pages WHERE id=1')
        audit = self.db.one("SELECT detail_json FROM audit_log WHERE action='recognize_done' ORDER BY id DESC LIMIT 1")
        return row, json.loads(audit['detail_json']).get('recheck')

    def test_corrects_and_labels(self):
        row, review = self.run_page(reply(sheet('99.00')))
        self.assertEqual(review['result'], 'corrected')
        self.assertIn('资产总计 100.00 90.00', row['model_text'])
        self.assertIn('局部复核修正：资产总计期末 99.00→100.00', row['model_label'])
        self.assertEqual(self.calls[0], {self.layout: 1})
        self.assertTrue(all(c == {self.vision: 1} for c in self.calls[1:]))  # 复核只占复核模型的名额

    def test_disabled_or_balanced(self):
        row, review = self.run_page(reply(sheet()))
        self.assertEqual((len(self.calls), review), (1, None))
        self.settings.base.recheck_model_id = -1
        row, review = self.run_page(reply(sheet('99.00')))
        self.assertEqual((len(self.calls), review), (1, None))



class Images(unittest.TestCase):
    def test_upright_and_band(self):
        if not pdf_render.available():
            self.skipTest('缺少 Pillow / pypdfium2')
        buffer = io.BytesIO()
        pdf_render.image_module().new('RGB', (200, 300), 'white').save(buffer, 'PNG')
        raw = buffer.getvalue()
        self.assertEqual(pdf_render.upright_jpeg(raw)[1:], (200, 300))
        self.assertEqual(pdf_render.upright_jpeg(raw, 90)[1:], (300, 200))
        band = pdf_render.band_jpeg(raw, None, [0.1, 0.5, 0.9, 0.52], band=0.1)
        with pdf_render.image_module().open(io.BytesIO(band)) as image:
            self.assertEqual(image.size, (328, 120))  # 宽 (0.91-0.09)*200、高 0.2*300，各放大 2 倍
        self.assertIsNone(pdf_render.band_jpeg(b'bad', None, [0, 0, 1, 1]))


if __name__ == '__main__':
    unittest.main()
