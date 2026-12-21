"""契约修订 33：流水余额断开时的局部复核。交易数据全部自造，模型用假回复。"""
import io
import json
import unittest
from unittest.mock import patch

from server import pdf_render, statement_recheck as sr

HEAD = '| 日期时间 | 流水号 | 摘要 | 交易金额 | 本次余额 |\n| --- | --- | --- | --- | --- |\n'
ROWS = ('| 20240501 101500 | 1001 | 转入 | 100.00 | 600.00 |\n'
        '|  | 某某 附言 |  |  |  |\n'
        '| 20240502 090000 | 1002 | 消费 | -50.00 | 552.00 |\n'
        '| 20240503 120000 | 1003 | 消费 | -30.00 | 522.00 |\n')
GROUND = json.dumps([{'item': '20240501 101500 1001', 'bbox_2d': [0, 100, 1000, 120]},
                     {'item': '20240502 090000 1002', 'bbox_2d': [0, 130, 1000, 150]}])


def fake(replies):
    calls = []

    def call(prompt, image, max_tokens):
        calls.append(prompt)
        return replies.pop(0)
    return call, calls


class Parse(unittest.TestCase):
    def test_breaks_and_keys(self):
        rows = sr.parse(HEAD + ROWS)
        self.assertEqual(len(rows), 3)
        self.assertEqual(sr.breaks(rows), [1])
        self.assertEqual(rows[1]['amount_raw'], '-50.00')
        self.assertEqual(rows[1]['key'], ('0502', '09:00:00'))

    def test_reread_without_header_uses_page_header(self):
        rows = sr.reread_rows('| 20240502 090000 | 1002 | 消费 | -48.00 | 552.00 |',
                              ['日期时间', '流水号', '摘要', '交易金额', '本次余额'])
        self.assertEqual(rows[0]['amount_raw'], '-48.00')


@patch.object(pdf_render, 'upright_jpeg', lambda raw, angle: (b'page', 100, 100))
@patch.object(pdf_render, 'band_jpeg', lambda raw, angle, box, band=0.06, scale=2: b'band')
class Run(unittest.TestCase):
    def test_corrects_misread_balance_and_shifts_regions(self):
        reread = ('| 日期时间 | 流水号 | 摘要 | 交易金额 | 本次余额 |\n|---|---|---|---|---|\n'
                  '| 20240501 101500 | 1001 | 转入 | 100.00 | 600.00 |\n'
                  '| 20240502 090000 | 1002 | 消费 | -50.00 | 550.00 |')
        # 原件 550、520，第二笔余额误读为 552：两处断开（第 2、3 笔），各读一次。
        call, calls = fake([GROUND, reread, reread])
        text = HEAD + ROWS.replace('522.00', '520.00')
        tail = text.index('20240503')
        regions = [dict(start=tail, end=tail + 10, bbox=[0, 0, 1, 1])]
        fixed, new_regions, record = sr.run(text, regions, b'raw', None, call)
        self.assertEqual(record['result'], 'corrected')
        self.assertIn('| -50.00 | 550.00 |', fixed)
        self.assertEqual(sr.breaks(sr.parse(fixed)), [])
        self.assertEqual(record['applied'], [dict(row='20240502 090000', field='balance', before='552.00',
                                                  after='550.00')])
        self.assertEqual(new_regions[0]['start'], fixed.index('20240503'))
        self.assertEqual(len(calls), 3)

    def test_inserts_missing_row(self):
        text = HEAD + ('| 20240501 101500 | 1001 | 转入 | 100.00 | 600.00 |\n'
                       '| 20240502 090000 | 1002 | 消费 | -50.00 | 548.00 |\n')
        reread = ('| 20240501 101500 | 1001 | 转入 | 100.00 | 600.00 |\n'
                  '| 20240501 235959 | 1009 | 短信费 | -2.00 | 598.00 |\n'
                  '| 20240502 090000 | 1002 | 消费 | -50.00 | 548.00 |')
        call, _ = fake([GROUND, reread])
        fixed, _, record = sr.run(text, None, b'raw', None, call)
        self.assertEqual(record['result'], 'corrected')
        self.assertIn('| 20240501 235959 | 1009 | 短信费 | -2.00 | 598.00 |\n| 20240502 090000', fixed)

    def test_inserts_into_html_table(self):
        text = ('<table><tr><td>日期时间</td><td>流水号</td><td>摘要</td><td>交易金额</td><td>本次余额</td></tr>'
                '<tr><td>20240501 101500</td><td>1001</td><td>转入</td><td>100.00</td><td>600.00</td></tr>'
                '<tr><td>20240502 090000</td><td>1002</td><td>消费</td><td>-50.00</td><td>548.00</td></tr></table>')
        reread = ('| 20240501 235959 | 1009 | 短信费 | -2.00 | 598.00 |\n'
                  '| 20240502 090000 | 1002 | 消费 | -50.00 | 548.00 |')
        call, _ = fake([GROUND, reread])
        fixed, _, record = sr.run(text, None, b'raw', None, call)
        self.assertEqual(record['result'], 'corrected')
        self.assertIn('<tr><td>20240501 235959</td><td>1009</td><td>短信费</td><td>-2.00</td><td>598.00</td></tr>'
                      '<tr><td>20240502 090000</td>', fixed)

    def test_same_reading_is_unchanged(self):
        reread = '| 20240502 090000 | 1002 | 消费 | -50.00 | 552.00 |'
        call, _ = fake([GROUND, reread])
        text = HEAD + ROWS
        fixed, _, record = sr.run(text, None, b'raw', None, call)
        self.assertEqual((record['result'], fixed), ('unchanged', text))

    def test_change_that_does_not_close_the_chain_is_rejected(self):
        reread = '| 20240502 090000 | 1002 | 消费 | -51.00 | 552.00 |'
        call, _ = fake([GROUND, reread])
        text = HEAD + ROWS
        fixed, _, record = sr.run(text, None, b'raw', None, call)
        self.assertEqual((record['result'], fixed), ('unresolved', text))

    def test_location_failure(self):
        call, calls = fake(['没有找到'])
        fixed, _, record = sr.run(HEAD + ROWS, None, b'raw', None, call)
        self.assertEqual((record['result'], len(calls)), ('failed', 1))

    def test_no_break_makes_no_call(self):
        call, calls = fake([])
        _, _, record = sr.run(HEAD + ROWS.replace('552.00', '550.00').replace('522.00', '520.00'),
                              None, b'raw', None, call)
        self.assertEqual((record['result'], calls), ('failed', []))


class Worker(unittest.TestCase):
    def test_change_summary(self):
        from server.queue_worker import _recheck_change
        self.assertEqual(_recheck_change(dict(row='20240502 090000', field='balance', before='552.00',
                                              after='550.00')), '20240502 090000 余额 552.00→550.00')
        self.assertEqual(_recheck_change(dict(row='x', field='insert', before='', after='20240501 235959 | 1009')),
                         '补漏行 20240501 235959')
        self.assertEqual(_recheck_change(dict(item='货币资金', col=0, before='1', after='2')), '货币资金期末 1→2')


if __name__ == '__main__':
    unittest.main()
