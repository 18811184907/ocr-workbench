"""契约修订 36：两行表头（发生额下分借方、贷方）与借贷标志列。交易数据全部自造，模型用假回复。"""
import json
import unittest
from decimal import Decimal
from unittest.mock import patch

from server import checks, ledger, pdf_render, statement_boundary as sb, statement_recheck as sr

SEP = '| --- | --- | --- | --- | --- | --- |\n'
UPPER = '| 日期 | 摘要 | 发生额 |  | 余额 | 对方户名 |\n'
LOWER = '|  |  | 借方 | 贷方 |  |  |\n'
S1 = '| 2024-05-01 | 转入 |  | 100.00 | 600.00 | 某某 |\n'
S2 = '| 2024-05-02 | 消费 | 50.00 |  | 550.00 |  |\n'
S3 = '| 2024-05-03 | 消费 | 30.00 |  | 520.00 |  |\n'
HTML_HEAD = ('<tr><td rowspan="2">日期</td><td rowspan="2">摘要</td><td colspan="2">发生额</td>'
             '<td rowspan="2">余额</td><td rowspan="2">对方户名</td></tr><tr><td>借方</td><td>贷方</td></tr>')
FLAG = '| 日期 | 摘要 | 借贷标志 | 交易金额 | 余额 | 对方户名 |\n' + SEP
F1 = '| 2024-05-01 | 转入 | 贷 | 100.00 | 600.00 | 某某 |\n'
F2 = '| 2024-05-02 | 消费 | 借 | 50.00 | 550.00 |  |\n'
F3 = '| 2024-05-03 | 消费 | 借 | 30.00 | 520.00 |  |\n'


def rows_html(markdown):
    return ''.join('<tr>' + ''.join('<td>{}</td>'.format(c.strip()) for c in line[1:-1].split('|')) + '</tr>'
                   for line in markdown.splitlines() if '---' not in line)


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


class TwoLineHeader(unittest.TestCase):
    def assert_read(self, text):
        result = merge(text)
        self.assertEqual([r[4:7] for r in result['rows']],
                         [['100.00', '', '600.00'], ['', '50.00', '550.00'], ['', '30.00', '520.00']])
        self.assertEqual((result['summary']['breaks'], warnings(text), sr.breaks(sr.parse(text))), ([], [], []))
        self.assertEqual(len(sr.parse(text)), 3)

    def test_markdown_variants(self):
        body = S1 + S2 + S3
        short = '| 日期 | 摘要 | 发生额 | 余额 | 对方户名 |\n'
        for name, head in (('sep_between', UPPER + SEP + LOWER), ('sep_after', UPPER + LOWER + SEP),
                           ('left_justified', UPPER + SEP + '| 借方 | 贷方 |  |  |  |  |\n'),
                           ('narrow', short + SEP + '| 借方 | 贷方 |\n'),
                           ('single_char', UPPER + SEP + LOWER.replace('借方', '借').replace('贷方', '贷')),
                           ('repeated', UPPER + SEP + '| 日期 | 摘要 | 借方 | 贷方 | 余额 | 对方户名 |\n')):
            with self.subTest(name):
                self.assert_read(head + body)

    def test_html_spans(self):
        text = '<table><tr><td colspan="6">账户交易明细</td></tr>' + HTML_HEAD + rows_html(S1 + S2 + S3) + '</table>'
        self.assert_read(text)
        self.assertEqual(merge(text)['rows'][0][7], '某某')

    def test_plain_text(self):
        text = '日期 摘要 发生额 余额 对方户名\n借方 贷方\n' + '\n'.join(
            ' '.join(line.replace('|', ' ').split()) for line in (S1 + S2 + S3).splitlines())
        self.assertEqual(merge(text)['summary']['expense_total'], '80.00')

    def test_second_header_line_naming_notes_is_kept(self):
        text = ('| 日期 | 摘要 | 交易金额 | 余额 |\n| 对方账号户名 | 附言 |  |  |\n| 20240501 | 转入 | 100.00 | 600.00 |\n'
                '| 622 | 某某 |  |  |\n')
        result = merge(text)
        self.assertEqual((result['columns'][7], result['rows'][0][7]), ('对方账号户名 附言', '622 某某'))

    @patch.object(pdf_render, 'upright_jpeg', lambda raw, angle: (b'page', 100, 100))
    @patch.object(pdf_render, 'band_jpeg', lambda raw, angle, box, band=0.06, scale=2: b'band')
    def test_recheck_in_page_and_across_pages(self):
        good = '<table>' + HTML_HEAD + rows_html(S1 + S2 + S3) + '</table>'
        bad = good.replace('<td>50.00</td><td></td>', '<td></td><td>50.00</td>')
        call = caller(ground('2024-05-02 消费'), UPPER + SEP + LOWER + S1 + S2)
        fixed, _, record = sr.run(bad, None, b'raw', None, call)
        self.assertEqual(record['result'], 'corrected')
        self.assertEqual([r['cells'] for r in sr.parse(fixed)], [r['cells'] for r in sr.parse(good)])
        self.assertIn('日期 | 摘要 | 借方 | 贷方 | 余额 | 对方户名', call.prompts[1])
        pages = sb.scan([dict(page_no=i + 1, status='done', text=t, regions=None, angle=None, edited=False,
                              load=lambda: b'raw') for i, t in enumerate((UPPER + SEP + LOWER + S1, S3))])
        self.assertEqual(sb.targets(pages), [0])
        results, _ = sb.run(*pages, caller(ground('2024-05-03 消费'), S2 + S3))
        self.assertEqual(results[1][0], S2 + S3)


class DirectionColumn(unittest.TestCase):
    def test_flags_give_direction(self):
        for head, out, into in (('借贷标志', '借', '贷'), ('收/支', '支', '收'), ('收支方向', '支出', '收入'),
                                ('D/C', 'D', 'C'), ('借贷标志(D/C)', 'D', 'C'), ('收入/支出', '支出', '收入')):
            text = (FLAG + F1 + F2 + F3).replace('借贷标志', head).replace('| 借 |', '| %s |' % out).replace(
                '| 贷 |', '| %s |' % into)
            for value in (text, '<table>' + rows_html(text) + '</table>',
                          '\n'.join(' '.join(line.replace('|', ' ').split()) for line in text.splitlines()
                                    if '---' not in line)):
                with self.subTest(head=head, value=value[:20]):
                    summary = merge(value)['summary']
                    self.assertEqual((summary['income_total'], summary['expense_total'], summary['breaks']),
                                     ('100.00', '80.00', []))
                    self.assertEqual((warnings(value), sr.breaks(sr.parse(value))), ([], []))

    def test_signed_amount_with_flag_is_not_flipped(self):
        self.assertEqual(merge((FLAG + F1 + F2).replace(' 50.00', ' -50.00'))['summary']['expense_total'], '50.00')

    def test_blank_flag_follows_balance_and_wrong_flag_is_reported(self):
        self.assertEqual(merge(FLAG + F1 + F2.replace('借', ' '))['summary']['expense_total'], '50.00')
        self.assertEqual(len(warnings(FLAG + F1 + F2.replace('借', '贷'))), 1)

    def test_balance_direction_is_not_transaction_direction(self):
        text = ('| 日期 | 摘要 | 借方 | 贷方 | 余额方向 | 余额 |\n' + SEP + '| 2024-05-01 | 转入 |  | 100.00 | 贷 | 600.00 |\n'
                '| 2024-05-02 | 消费 | 50.00 |  | 贷 | 550.00 |\n')
        self.assertEqual((merge(text)['summary']['expense_total'], warnings(text)), ('50.00', []))

    @patch.object(pdf_render, 'upright_jpeg', lambda raw, angle: (b'page', 100, 100))
    @patch.object(pdf_render, 'band_jpeg', lambda raw, angle, box, band=0.06, scale=2: b'band')
    def test_recheck_fixes_flag_and_amount(self):
        good = FLAG + F1 + F2 + F3
        for bad, before in ((good.replace(F2, F2.replace('借', '贷')), '贷 50.00'),
                            (good.replace(' 50.00', ' 56.00'), '借 56.00')):
            fixed, _, record = sr.run(bad, None, b'raw', None, caller(ground('2024-05-02 消费'), F1 + F2))
            self.assertEqual((record['result'], fixed), ('corrected', good))
            self.assertEqual((record['applied'][0]['before'], record['applied'][0]['after']), (before, '借 50.00'))
        self.assertEqual(sr.parse(good)[1]['amount'], Decimal('-50.00'))


if __name__ == '__main__':
    unittest.main()
