"""契约修订 48：表格合计核对。数据全部自造。"""
import json
import unittest

import test_model_concurrency
from server import checks, excel_export
from server.config import load_config
from server.documents import Documents, document_checks
from server.runtime_settings import RuntimeSettings

HEAD = '| 项目 | 金额 | 比例（%） |\n|---|---|---|\n'


def page(no, text, status='done'):
    return dict(page_no=no, text=text, status=status)


def found(*texts, status='done'):
    groups = checks.evaluate([page(i, t, status) for i, t in enumerate(texts, 1)], False, False, True)
    return [[w['message'] for w in group if w['code'] == 'check_footing'] for group in groups]


def table(*rows, head=HEAD):
    return head + ''.join('| {} |\n'.format(' | '.join(row)) for row in rows)


class Footing(unittest.TestCase):
    def test_mismatch_on_one_page(self):
        text = '（一）应收款\n' + table(('甲', '1,000.00', '50'), ('乙', '900.00', '50'), ('合 计', '2,000.00', '100'))
        self.assertEqual(found(text), [['第 1 页：「（一）应收款」明细之和与合计不符：金额 1,900.00 ≠ 2,000.00（差 -100.00），'
                                        '请核对明细金额或是否漏行']])

    def test_across_pages(self):
        first = '应收款\n' + table(('甲', '1,000.00', '50'), ('乙', '900.00', '45'))
        good, bad = (table(('丙', '100.00', '5'), ('合计', total, '100')) for total in ('2,000.00', '2,300.00'))
        self.assertEqual(found(first, good), [[], []])
        self.assertEqual(found(first, bad)[0], [])
        self.assertTrue(found(first, bad)[1][0].startswith('第 1 页、第 2 页：「应收款」'))
        self.assertIn('（差 -300.00）', found(first, bad)[1][0])

    def test_reprinted_rows_count_once(self):
        top = table(('甲', '10.00', '50'), ('乙', '5.00', '25'))
        self.assertEqual(found(top, top + '| 丙 | 5.00 | 25 |\n| 合计 | 20.00 | 100 |\n'), [[], []])

    def test_readings_that_agree_are_quiet(self):
        for label, rows in (
                ('减去', (('原值', '100.00', ''), ('减：税', '30.00', ''), ('合计', '70.00', ''))),
                ('负数', (('甲', '(5.00)', ''), ('乙', '8.00', ''), ('合计', '3.00', ''))),
                ('空格和横线', (('甲', '-', ''), ('乙', '8.00', ''), ('丙', '', ''), ('合计', '8.00', ''))),
                ('其中', (('甲', '5.00', ''), ('其中：子一', '3.00', ''), ('子二', '2.00', ''), ('乙', '1.00', ''), ('合计', '6.00', ''))),
                ('编号', (('一、甲', '5.00', ''), ('子一', '3.00', ''), ('子二', '2.00', ''), ('二、乙', '1.00', ''), ('合计', '6.00', ''))),
                ('小计', (('甲', '5.00', ''), ('小计', '5.00', ''), ('乙', '1.00', ''), ('合计', '7.00', ''))),
                ('两行合计', (('甲', '5.00', ''), ('合计', '6.00', ''), ('乙', '1.00', ''), ('合计', '7.00', ''))),
                ('读不成数', (('甲', '5.0O', ''), ('乙', '1.00', ''), ('合计', '7.00', ''))),
                ('明细全空', (('甲', '', ''), ('乙', '-', ''), ('合计', '7.00', ''))),
                ('比例舍入', (('甲', '1.00', '33.33'), ('乙', '2.00', '66.66'), ('合计', '3.00', '100'))),
                ('合计后另有行', (('甲', '1.00', ''), ('乙', '2.00', ''), ('合计', '3.00', ''), ('减：坏账', '1.00', '')))):
            with self.subTest(label):
                self.assertEqual(found(table(*rows)), [[]])

    def test_dates_in_header(self):
        text = ('<table><tr><td rowspan="2">项目</td><td colspan="2">2024.12.31</td></tr><tr><td>余额</td><td>准备</td></tr>'
                '<tr><td>甲</td><td>5.00</td><td>1.00</td></tr><tr><td>合计</td><td>6.00</td><td>1.00</td></tr></table>')
        self.assertEqual(excel_export._head_rows(excel_export.tables(text)[0][0]), 2)
        self.assertIn('2024.12.31余额 5.00 ≠ 6.00', found(text)[0][0])

    def test_uncertain_tables_are_skipped(self):
        bad = table(('甲', '1.00', ''), ('乙', '2.00', ''), ('合计', '9.00', ''))
        self.assertEqual(found('| 甲 | 1.00 |\n|---|---|\n| 合计 | 9.00 |\n'), [[]])      # 没有表头
        self.assertEqual(found(bad, status='truncated'), [[]])
        other = '| 名称 | 数额 | 备注 |\n|---|---|---|\n| 丙 | 1.00 |  |\n'
        self.assertEqual(found(other, bad), [[], []])            # 可能是上一页的后半截
        self.assertEqual(len(found(other, '新标题\n' + bad)[1]), 1)
        self.assertEqual(len(found(other + '附注说明\n', bad)[1]), 1)

    def test_statement_and_default_are_unchanged(self):
        bad = [page(1, table(('甲', '1.00', ''), ('合计', '9.00', '')))]
        self.assertEqual(checks.evaluate(bad, False), [[]])


class PageDetail(unittest.TestCase):
    def setUp(self):
        test_model_concurrency.ModelConcurrencyTests.setUp(self)
        self.settings = self.worker.config = RuntimeSettings(self.db, load_config(environ={}))

    def test_page_agrees_with_document_and_setting_turns_it_off(self):
        self.db.execute('UPDATE documents SET strategy=? WHERE id=1', (json.dumps(dict(code='general')),))
        for no, text in ((1, table(('甲', '1.00', ''), ('乙', '2.00', ''))), (2, table(('丙', '3.00', ''), ('合计', '9.00', '')))):
            self.db.execute("UPDATE pages SET status='done',text=? WHERE document_id=1 AND page_no=?", (text, no))
        docs = Documents(self.db, self.worker)
        rows = self.db.query('SELECT * FROM pages WHERE document_id=1 AND page_no<3 ORDER BY page_no')
        shown = lambda row: [w['message'][:14] for w in docs.page_detail(row)['warnings'] if w['code'] == 'check_footing']
        self.assertEqual([shown(row) for row in rows], [[], ['第 1 页、第 2 页：表格']])
        doc = self.db.one('SELECT * FROM documents WHERE id=1')
        whole = document_checks(self.db, self.settings, doc, rows)
        self.assertEqual([len(group) for group in whole], [0, 1])
        self.settings.base.financial_check = False
        self.assertEqual(shown(rows[1]), [])


if __name__ == '__main__':
    unittest.main()
