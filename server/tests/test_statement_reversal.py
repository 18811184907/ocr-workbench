"""契约修订 37：流水中的红字冲正。交易数据全部自造，模型用假回复。"""
import json
import unittest
from unittest.mock import patch

from server import checks, ledger, pdf_render, statement_boundary as sb, statement_recheck as sr

HEAD = '| 日期 | 摘要 | 收入 | 支出 | 余额 |\n| --- | --- | --- | --- | --- |\n'
A = '| 2024-05-01 | 转入 | 100.00 |  | 600.00 |\n'
B = '| 2024-05-02 | 消费 |  | 50.00 | 550.00 |\n'
C = '| 2024-05-03 | 消费冲正 |  | -50.00 | 600.00 |\n'
D = '| 2024-05-04 | 入账冲正 | -100.00 |  | 500.00 |\n'
FLAG = '| 日期 | 摘要 | 借贷标志 | 金额 | 余额 |\n| --- | --- | --- | --- | --- |\n'
FLAGGED = ('| 2024-05-01 | 转入 | 贷 | 100.00 | 600.00 |\n| 2024-05-02 | 消费 | 借 | 50.00 | 550.00 |\n'
           '| 2024-05-03 | 消费冲正 | 借 | -50.00 | 600.00 |\n| 2024-05-04 | 入账冲正 | 贷 | -100.00 | 500.00 |\n')


def merge(*texts):
    return ledger.merge([dict(page_no=i + 1, text=t, status='done') for i, t in enumerate(texts)])


def warnings(text):
    return [w['message'] for w in checks.evaluate([dict(page_no=1, text=text, status='done')], True)[0]]


def caller(*replies):
    replies = list(replies)
    return lambda prompt, image, max_tokens: replies.pop(0)


GROUND = json.dumps([{'item': '2024-05-03 消费冲正', 'bbox_2d': [0, 300, 1000, 320]}])


class Reversal(unittest.TestCase):
    def test_reversal_stays_in_its_column_and_offsets_total(self):
        for text in (HEAD + A + B + C + D, FLAG + FLAGGED, (HEAD + A + B + C + D).replace('|  |', '| 0.00 |').replace('|', ' ')):
            with self.subTest(text[:20]):
                result = merge(text)
                self.assertEqual([r[4:6] for r in result['rows']],
                                 [['100.00', ''], ['', '50.00'], ['', '-50.00'], ['-100.00', '']])
                s = result['summary']
                self.assertEqual((s['income_count'], s['income_total'], s['expense_count'], s['expense_total'], s['breaks']),
                                 (2, '0.00', 2, '0.00', []))
                self.assertEqual([r[-1] for r in result['rows']][2:], ['余额连续；红字冲正'] * 2)
                self.assertEqual((warnings(text), sr.breaks(sr.parse(text))), ([], []))

    def test_page_totals_count_reversal_on_its_side(self):
        total = '支出笔数：2 收入笔数：2\n支出算数合计：0.00 收入算数合计：0.00\n'
        self.assertEqual(warnings(total + HEAD + A + B + C + D), [])

    def test_expenses_printed_negative_are_ordinary(self):
        text = HEAD + B.replace('50.00 |', '-50.00 |', 1) + '| 2024-05-03 | 消费 |  | -30.00 | 520.00 |\n'
        result = merge(text)
        self.assertEqual((result['summary']['expense_total'], result['summary']['breaks']), ('80.00', []))
        self.assertEqual([r[-1] for r in result['rows']], ['', '余额连续'])

    def test_first_row_follows_how_other_expenses_are_printed(self):
        first = merge(HEAD + C + '| 2024-05-04 | 消费 |  | 20.00 | 580.00 |\n')['rows'][0]
        self.assertEqual((first[5], first[-1]), ('-50.00', '红字冲正'))
        alone = merge(HEAD + C + A.replace('600.00', '700.00'))['rows'][0]
        self.assertEqual((alone[5], alone[-1]), ('50.00', '支出为负数，可能是冲正，暂按支出计'))

    def test_wrong_reversal_is_still_reported(self):
        text = HEAD + A + B + C.replace('600.00', '610.00')
        self.assertEqual((len(merge(text)['summary']['breaks']), len(warnings(text))), (1, 1))

    @patch.object(pdf_render, 'upright_jpeg', lambda raw, angle: (b'page', 100, 100))
    @patch.object(pdf_render, 'band_jpeg', lambda raw, angle, box, band=0.06, scale=2: b'band')
    def test_missing_minus_sign_is_restored(self):
        good = HEAD + A + B + C + D
        fixed, _, record = sr.run(good.replace('| -50.00', '| 50.00'), None, b'raw', None, caller(GROUND, B + C))
        self.assertEqual((record['result'], fixed), ('corrected', good))
        self.assertEqual((record['applied'][0]['before'], record['applied'][0]['after']), ('支出 50.00', '支出 -50.00'))
        fixed, _, record = sr.run(good.replace('| -100.00', '| 100.00'), None, b'raw', None,
                                  caller(GROUND.replace('05-03 消费冲正', '05-04 入账冲正'), C + D))
        self.assertEqual((record['result'], fixed), ('corrected', good))
        pages = sb.scan([dict(page_no=i + 1, status='done', text=t, regions=None, angle=None, edited=False,
                              load=lambda: b'raw') for i, t in enumerate((HEAD + A + B, C + D))])
        self.assertEqual(sb.targets(pages), [])
        pages[1]['text'] = (C + D).replace('| -50.00', '| 50.00')
        self.assertEqual(sb.targets(sb.scan(pages)), [0])
        self.assertEqual(sb.run(*pages, caller(GROUND, C))[0][1][0], C + D)


if __name__ == '__main__':
    unittest.main()
