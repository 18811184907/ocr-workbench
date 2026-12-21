"""契约修订 35：收入、支出分列的流水——合并、核验与局部复核。交易数据全部自造，模型用假回复。"""
import json
import unittest
from decimal import Decimal
from unittest.mock import patch

from server import checks, ledger, pdf_render, statement_boundary as sb, statement_recheck as sr

COLUMNS = '| 交易日期 | 摘要 | 收入 | 支出 | 余额 | 对方户名 | 备注 |\n'
HEAD = COLUMNS + '| --- | --- | --- | --- | --- | --- | --- |\n'
R1 = '| 2024-05-01 | 转入 | 100.00 |  | 600.00 | 某某 |  |\n'
R2 = '| 2024-05-02 | 消费 |  | 50.00 | 550.00 |  |  |\n'
R3 = '| 2024-05-03 | 消费 | 0.00 | 30.00 | 520.00 |  |  |\n'
R4 = '| 2024-05-04 | 工资 | 80.00 |  | 600.00 |  |  |\n'


def html(markdown):
    return '<table>' + ''.join('<tr>' + ''.join('<td>{}</td>'.format(c.strip()) for c in line[1:-1].split('|')) + '</tr>'
                               for line in markdown.splitlines() if '---' not in line) + '</table>'


def plain(markdown):
    return '\n'.join(' '.join(line.replace('|', ' ').split()) for line in markdown.splitlines() if '---' not in line)


def merge(*texts):
    return ledger.merge([dict(page_no=i + 1, text=t, status='done') for i, t in enumerate(texts)])


def warnings(*texts):
    pages = [dict(page_no=i + 1, text=t, status='done') for i, t in enumerate(texts)]
    return [w['message'] for page in checks.evaluate(pages, True) for w in page]


def ground(label):
    return json.dumps([{'item': label, 'bbox_2d': [0, 300, 1000, 320]}])


def caller(*replies):
    replies, prompts = list(replies), []

    def call(prompt, image, max_tokens):
        prompts.append(prompt)
        return replies.pop(0)
    call.prompts = prompts
    return call


class Reading(unittest.TestCase):
    def test_every_format_keeps_direction_and_raises_no_false_warning(self):
        text = HEAD + R1 + R2 + R3 + R4
        for name, value in (('markdown', text), ('html', html(text)), ('plain', plain(text)),
                            ('compact', html(text).replace('2024-05-', '202405'))):
            with self.subTest(name):
                summary = merge(value)['summary']
                self.assertEqual((summary['income_total'], summary['expense_total']), ('180.00', '80.00'))
                self.assertEqual((summary['breaks'], summary['issues'], warnings(value)), ([], [], []))
                self.assertEqual(sr.breaks(sr.parse(value)), [])
                self.assertEqual(len(sr.parse(value)), 4)

    def test_real_break_is_warned_and_headerless_page_continues(self):
        wrong = R4.replace('600.00', '610.00')
        self.assertEqual(warnings(HEAD + R1 + R2, R3 + R4), [])
        self.assertEqual(len(warnings(HEAD + R1 + R2, R3 + wrong)), 1)
        self.assertIn('应为 600.00', warnings(HEAD + R1 + R2, R3 + wrong)[0])

    def test_debit_credit_headers(self):
        text = (HEAD + R1 + R2).replace('收入', '贷方发生额').replace('支出', '借方发生额')
        self.assertEqual(merge(text)['summary']['expense_total'], '50.00')

    def test_dropped_empty_cell_is_not_read_by_shifted_columns(self):
        # 模型漏掉空的收入格：支出 50 落到收入列、余额落到支出列，对方账号落到余额列。
        shifted = '| 2024-05-02 | 消费 | 50.00 | 550.00 | 62220000 | 备注 |\n'
        result = merge(HEAD + R1 + shifted)
        self.assertEqual((result['summary']['expense_total'], result['summary']['breaks']), ('50.00', []))

    def test_unknown_direction_is_noted(self):
        result = merge(plain(HEAD + R2 + R4.replace('600.00', '630.00')))
        self.assertIn('收入、支出未能区分', result['rows'][0][-1])
        self.assertNotIn('未能区分', result['rows'][1][-1])

    def test_combined_column_is_signed_amount(self):
        text = ('| 日期 | 摘要 | 收入/支出金额 | 余额 |\n| 2024-05-01 | 转入 | 100.00 | 600.00 |\n'
                '| 2024-05-02 | 消费 | -50.00 | 550.00 |')
        self.assertEqual(merge(text)['summary']['expense_total'], '50.00')

    def test_cell_spans_match_cells(self):
        for text in (HEAD + R2, html(HEAD + R2)):
            row, = sr.parse(text)
            start, end = sr._row_span(text, row, 0)
            self.assertEqual([text[a:b] for a, b in sr._cell_spans(text, start, end)], row['cells'])


@patch.object(pdf_render, 'upright_jpeg', lambda raw, angle: (b'page', 100, 100))
@patch.object(pdf_render, 'band_jpeg', lambda raw, angle, box, band=0.06, scale=2: b'band')
class Recheck(unittest.TestCase):
    def test_amount_in_wrong_column_is_moved(self):
        good = HEAD + R1 + R2 + R4.replace('600.00', '630.00')
        bad = good.replace(' |  | 50.00 |', ' | 50.00 |  |')
        for convert in (str, html):
            call = caller(ground('2024-05-02 消费'), R1 + R2)
            fixed, _, record = sr.run(convert(bad), None, b'raw', None, call)
            self.assertEqual(record['result'], 'corrected')
            self.assertEqual(sr.parse(fixed)[1]['amount'], Decimal('-50.00'))
            self.assertEqual(merge(fixed)['summary']['breaks'], [])
            self.assertEqual(record['applied'], [dict(row='2024-05-02', field='amount', before='收入 50.00',
                                                      after='支出 50.00')])
            self.assertIn('另一列留空', call.prompts[1])

    def test_misread_amount_and_balance(self):
        good = HEAD + R1 + R2 + R3
        for bad in (good.replace('| 50.00 |', '| 56.00 |'), good.replace('550.00', '556.00')):
            for convert in (str, html):
                label = ground('2024-05-02 消费')
                fixed, _, record = sr.run(convert(bad), None, b'raw', None, caller(label, R1 + R2, R2 + R3))
                self.assertEqual((record['result'], [r['cells'] for r in sr.parse(fixed)]),
                                 ('corrected', [r['cells'] for r in sr.parse(good)]))

    def test_missing_row(self):
        for convert in (str, html):
            fixed, _, record = sr.run(convert(HEAD + R1 + R3), None, b'raw', None,
                                      caller(ground('2024-05-03 消费'), R1 + R2 + R3))
            self.assertEqual((record['result'], len(sr.parse(fixed))), ('corrected', 3))
            self.assertEqual(warnings(fixed), [])

    def test_across_pages_with_inherited_header(self):
        def pages(*texts):
            return sb.scan([dict(page_no=i + 1, status='done', text=t, regions=None, angle=None, edited=False,
                                 load=lambda: b'raw') for i, t in enumerate(texts)])
        self.assertEqual(sb.targets(pages(HEAD + R1 + R2, R3 + R4)), [])
        for convert in (str, html):
            pair = pages(convert(HEAD + R1), convert(R3 + R4))
            self.assertEqual(sb.targets(pair), [0])
            results, record = sb.run(*pair, caller(ground('2024-05-03 消费'), R2 + R3))
            self.assertEqual(record['result'], 'corrected')
            self.assertEqual(results[1][0], convert(R2 + R3 + R4))
        wrong = R3.replace('0.00 | 30.00 |', '30.00 |  |')
        results, record = sb.run(*pages(HEAD + R1 + R2, wrong + R4), caller(ground('2024-05-03 消费'), R3))
        self.assertEqual((record['applied'][0]['before'], record['applied'][0]['after']), ('收入 30.00', '支出 30.00'))
        self.assertIn('| 0.00 | 30.00 | 520.00 |', results[1][0])


if __name__ == '__main__':
    unittest.main()
