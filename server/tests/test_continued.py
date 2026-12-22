"""契约修订 47：普通表格跨页合并。数据全部自造。"""
import unittest

from test_excel_export import build, merged
from server import excel_export as ex

HEAD = '| 项 目 | 期末余额 | 期初余额 |\n|---|---|---|\n'
FIRST = '甲公司\n2025年度附注\n（一）应收款\n' + HEAD + '| 单位甲 | 1,000.00 | 900.00 |\n| 单位乙 | 200.00 | - |\n'
REST = '| 单位丙 | 30.00 | 20.00 |\n| 合 计 | 1,230.00 | 920.00 |\n'
RULE = '|---|---|---|\n'


def joined(*texts, status=None):
    pages = [dict(page_no=i, text=t, status=(status or {}).get(i, 'done')) for i, t in enumerate(texts, 1)]
    return ex._page_tables(pages, [[] for _ in pages])[0]


def names(*texts, **options):
    return [item['name'] for item in joined(*texts, **options)]


class Continued(unittest.TestCase):
    def test_repeated_head_is_dropped(self):
        item, = joined(FIRST, '甲公司\n2025年度附注\n（印章）甲公司 123\n' + HEAD.replace('项 目', '项目') + REST + '\n- 2 -')
        self.assertEqual([row[0] for row in item['table']['rows']], ['项 目', '单位甲', '单位乙', '单位丙', '合 计'])
        self.assertEqual((item['name'], item['sources']), ('第1-2页', [1, 1, 1, 2, 2]))

    def test_headless_rows_follow(self):
        self.assertEqual(names(FIRST, '甲公司\n2025年度附注\n' + REST.replace('\n', '\n' + RULE, 1)), ['第1-2页'])
        only_head = '（一）应收款\n' + HEAD
        self.assertEqual(names(only_head, REST.replace('\n', '\n' + RULE, 1)), ['第1-2页'])

    def test_three_pages_and_first_page_without_running_head(self):
        middle = '丙集团报告\n' + HEAD + '| 单位丁 | 5.00 | 6.00 |\n'
        item, = joined('封面标题\n' + HEAD + '| 单位甲 | 1.00 | 2.00 |\n', middle, middle.replace('丁', '戊'), '丙集团报告\n正文')
        self.assertEqual(item['sources'], [1, 1, 2, 3])
        self.assertEqual(item['name'], '第1-3页')

    def test_other_tables_stay_apart(self):
        second = HEAD + REST
        for label, texts in (
                ('新标题', (FIRST, '甲公司\n2025年度附注\n（二）预付款\n' + second)),
                ('表后有附注', (FIRST + '注：以上为原值。\n', second)),
                ('上表已合计', (FIRST + '| 合计 | 1,200.00 | 900.00 |\n', second)),
                ('编号不同', ('表1 明细情况说明\n' + HEAD + '| 甲 | 1.00 | 2.00 |\n', '表2 明细情况说明\n' + second)),
                ('列数不同', (FIRST, '| 单位丙 | 30.00 |\n|---|---|\n')),
                ('另一表头', (FIRST, '| 名称 | 金额 | 备注 |\n' + RULE + '| 丙 | 1.00 | 无 |\n')),
                ('编号接金额', (FIRST, '| 证件号码 | 0012 |  |\n' + RULE)),
                ('隔了一页', (FIRST, '正文', second))):
            with self.subTest(label):
                self.assertFalse([name for name in names(*texts) if name.startswith('第1-')])

    def test_same_title_elsewhere_is_not_a_running_head(self):
        """合并报表和母公司报表的同名标题各出现一次，不能当成页眉。"""
        cash, profit = '现金流量表\n' + HEAD + '| 销售 | 1.00 | 2.00 |\n', '利润表\n' + HEAD + '| 收入 | 1.00 | 2.00 |\n'
        self.assertEqual(names(profit, cash, profit, cash), ['第1页', '第2页', '第3页', '第4页'])

    def test_incomplete_page_is_not_joined(self):
        self.assertEqual(len(names(FIRST, HEAD + REST, status={1: 'truncated'})), 2)

    def test_continued_mark_allows_text_only_rows(self):
        top = '| 序号 | 事项 | 说明 |\n' + RULE + '| 一 | 甲 | 子 |\n| 二 | 乙 | 丑 |\n'
        rest = '| 三 | 丙 | 寅 |\n' + RULE
        self.assertEqual(names(top, rest), ['第1页', '第2页'])
        self.assertEqual(names(top, '续表\n' + rest), ['第1-2页'])

    def test_reprinted_rows_and_merges(self):
        head = ('<table><tr><td rowspan="2">账龄</td><td colspan="2">期末</td></tr><tr><td>金额</td><td>比例（%）</td></tr>'
                '<tr><td>1年以内</td><td>80.00</td><td>80.00</td></tr>')
        item, = joined(head + '</table>', head.replace('（%）', ' (%)') + '<tr><td rowspan="2">1-2年</td><td>15.00</td><td>15.00</td></tr>'
                       '<tr><td>5.00</td><td>5.00</td></tr></table>')
        self.assertEqual([row[1] for row in item['table']['rows']], ['期末', '金额', '80.00', '15.00', '5.00'])
        self.assertEqual(item['table']['merges'], [(0, 0, 1, 0), (0, 1, 0, 2), (3, 0, 4, 0)])
        self.assertEqual((item['reprinted'], item['sources']), (1, [1, 1, 1, 2, 2]))


class Workbook(unittest.TestCase):
    def test_sheet_index_and_marks(self):
        notes = [[], [dict(code='check_total', message='第 2 页：“单位丙项目”不符')]]
        book = build(FIRST, HEAD + REST.replace('单位丙', '单位丙项目'), warnings=notes)
        sheet = book['第1-2页']
        self.assertEqual([sheet['D%d' % r][1] for r in range(1, 6)], ['原件页码', '1', '1', '2', '2'])
        self.assertEqual(sheet['B4'][:2], ('n', '30.00'))
        self.assertNotEqual(sheet['A4'][3], sheet['A3'][3])
        self.assertEqual([book['目录'][c + '2'][1] for c in 'ABCF'], ['第1-2页', '1-2', '（一）应收款', '跨页合并'])

    def test_merged_export(self):
        _, book = merged(('附注.pdf', False, FIRST, HEAD + REST), ('其他.pdf', False, '文字'))
        self.assertIn('1.附注 第1-2页', book)
        self.assertEqual(book['表格目录']['G2'][1], '跨页合并')


if __name__ == '__main__':
    unittest.main()
