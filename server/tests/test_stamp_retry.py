"""契约修订 39：红章遮挡处的表格重读、期间列名。只使用虚构报表和本地替身。"""
import io
import json
import unittest

import test_table_retry
from test_layout import layout_reply
from server import checks, pdf_render
from server.queue_worker import keep_seals

HEAD = '<tr><td>项目</td><td>行次</td><td>年初数</td><td>期末数</td></tr>'
ROWS = ''.join('<tr><td>甲{0}</td><td>{0}</td><td>1{0}.00</td><td>2{0}.00</td></tr>'.format(n) for n in range(5))
GOOD = '<table>' + HEAD + ROWS + '<tr><td>乙</td><td>2</td><td>30.00</td><td>40.00</td></tr></table>'
BAD = '<table>' + HEAD + ROWS + '<tr><td>乙</td><td colspan="3">40.00</td></tr></table>'


def page(content, seal=None):
    blocks = [dict(block_label='table', block_bbox=[0, 0, 900, 900], block_content=content)]
    if seal:
        blocks.append(dict(block_label='seal', block_bbox=[500, 500, 700, 700], block_content=seal))
    return layout_reply(blocks)


def picture(red):
    module = pdf_render.image_module()
    image = module.new('RGB', (400, 400), (255, 255, 255))
    image.paste((20, 20, 20), (10, 10, 60, 60))
    if red:
        image.paste((220, 60, 60), (200, 200, 300, 300))
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return buffer.getvalue()


@unittest.skipUnless(pdf_render.available(), '缺少 Pillow / pypdfium2')
class Image(unittest.TestCase):
    def test_red_seal_detected(self):
        self.assertTrue(pdf_render.has_red(picture(True)))
        self.assertFalse(pdf_render.has_red(picture(False)))
        self.assertFalse(pdf_render.has_red(b'not an image'))

    def test_stamp_fades_and_black_stays(self):
        with pdf_render.image_module().open(io.BytesIO(pdf_render.enhance(picture(True), 'stamp'))) as image:
            self.assertGreater(min(image.getpixel((250, 250))), 200)
            self.assertLess(max(image.getpixel((30, 30))), 60)


class Issues(unittest.TestCase):
    def test_gap_cells(self):
        self.assertEqual(checks.table_issues(BAD)['gaps'], 1)
        self.assertEqual(checks.table_issues(GOOD)['gaps'], 0)
        # 跨列的文字标题不是异常。
        self.assertEqual(checks.table_issues('<table><tr><td colspan="3">补充资料</td></tr></table>')['gaps'], 0)

    def test_seal_text_carried_over(self):
        first = ('正文\n\n（印章）某公司', 'stop', 'done', [dict(bbox=[0, 0, 1, 1], start=4, end=11)])
        text, _, _, regions = keep_seals(first, ('新正文', 'stop', 'done', None))
        self.assertEqual(text, '新正文\n\n（印章）某公司')
        self.assertEqual(text[regions[0]['start']:regions[0]['end']], '（印章）某公司')


class Periods(unittest.TestCase):
    def test_labels_from_header(self):
        self.assertEqual(checks.periods('| 资产 | 行次 | 年初数 | 期末数 | 负债 | 行次 | 年初数 | 期末数 |'), ('年初', '期末'))
        self.assertEqual(checks.periods('| 项目 | 期末余额 | 期初余额 |'), ('期末', '期初'))
        self.assertEqual(checks.periods('| 项目 | 行次 | 本月数 | 本年累计数 |'), ('本月数', '本年累计数'))
        self.assertEqual(checks.periods('货币资金 1.00 2.00', ('年初', '期末')), ('年初', '期末'))
        self.assertEqual((checks.end_column(('年初', '期末')), checks.end_column(('期末', '期初'))), (1, 0))

    def test_warning_uses_printed_order(self):
        text = '\n'.join(['| 资产 | 年初数 | 期末数 |', '| 流动资产： | | |', '| 货币资金 | 1.00 | 5.00 |',
                          '| 存货 | 2.00 | 6.00 |', '| 流动资产合计 | 9.00 | 11.00 |'])
        found = checks.evaluate([dict(page_no=1, text=text, status='done')], False, True)[0]
        self.assertEqual([w['message'].split('：')[1] for w in found], ['流动资产合计年初'])


class Worker(test_table_retry.Worker):
    """沿用修订 29 的替身；同名父类用例在此不重复执行。"""

    def setUp(self):
        super().setUp()
        from unittest.mock import patch
        self.red = patch('server.queue_worker.pdf_render.has_red', return_value=True)
        self.has_red = self.red.start()
        self.addCleanup(self.red.stop)

    def attempt(self, replies, code='other'):
        row, _ = self.run_page(replies, code)
        audit = self.db.one("SELECT detail_json FROM audit_log WHERE action='recognize_done' ORDER BY id DESC LIMIT 1")
        return row, json.loads(audit['detail_json']).get('stamp_retry')

    def test_better_reread_is_used(self):
        row, trail = self.attempt([page(BAD, '某公司'), page(GOOD)])
        self.assertEqual(self.sent[1:], [b'stamp'])
        self.assertEqual((trail['chosen'], trail['before']['gaps'], trail['after']['gaps']), ('stamp', 1, 0))
        self.assertIn('30.00', row['model_text'])
        self.assertTrue(row['model_text'].endswith('（印章）某公司'))
        self.assertIn('淡化红章', row['model_label'])

    def test_lost_amount_or_no_gain_keeps_original(self):
        lost = GOOD.replace('20.00', '99.00')      # 原有的 20.00 不见了，且无勾稽可证
        fewer = GOOD.replace('30.00', '')      # 合并格没了，但没有找回金额
        for second in (lost, BAD, fewer):
            row, trail = self.attempt([page(BAD), page(second)])
            self.assertEqual(trail['chosen'], 'original')
            self.assertNotIn('30.00', row['model_text'])

    def test_not_triggered(self):
        self.assertIsNone(self.attempt([page(GOOD)])[1])
        plain = BAD.replace('.00', '')
        self.assertIsNone(self.attempt([page(plain)])[1])      # 没有金额的表格不处理
        self.has_red.return_value = False
        self.assertIsNone(self.attempt([page(BAD)])[1])
        self.has_red.return_value = True
        self.settings.base.table_retry_limit = 0
        self.assertIsNone(self.attempt([page(BAD)])[1])

    def test_service_error_keeps_original(self):
        row, trail = self.attempt([page(BAD), layout_reply(error=1)])
        self.assertEqual((row['status'], trail['chosen']), ('done', 'original'))
        self.assertIn('error', trail)


for name in [n for n in dir(test_table_retry.Worker) if n.startswith('test_')]:
    if name not in Worker.__dict__:
        setattr(Worker, name, None)
del name


if __name__ == '__main__':
    unittest.main()
