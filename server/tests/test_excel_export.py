"""契约修订 38：导出 Excel。数据全部自造；按 XML 直接核对写出的单元格。"""
import datetime
import io
import json
import unittest
import zipfile
from decimal import Decimal
from xml.etree import ElementTree

import test_model_concurrency
from server import excel_export as ex, workbook
from server.api import route_exists
from server.documents import Documents
from server.ocr_client import ServiceError
from server.workbook import Cell

NS = {'m': workbook.MAIN}


def read(data):
    """→ {工作表名: {单元格: (类型, 内容, 数字格式, 底色序号)}}，并确认每个部件都是合法 XML。"""
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        parts = {name: ElementTree.fromstring(archive.read(name)) for name in archive.namelist()}
    styles = parts['xl/styles.xml']
    formats = {f.get('numFmtId'): f.get('formatCode') for f in styles.iterfind('.//m:numFmt', NS)}
    looks = [(formats.get(x.get('numFmtId')), int(x.get('fillId'))) for x in styles.find('m:cellXfs', NS)]
    result = {}
    for number, sheet in enumerate(parts['xl/workbook.xml'].iterfind('.//m:sheet', NS), 1):
        cells = {}
        for cell in parts['xl/worksheets/sheet{}.xml'.format(number)].iterfind('.//m:c', NS):
            text = ''.join(cell.itertext())
            cells[cell.get('r')] = ('s' if cell.get('t') == 'inlineStr' else 'n', text) + looks[int(cell.get('s'))]
        result[sheet.get('name')] = cells
    result['_parts'] = parts
    return result


def build(*texts, bank=False, warnings=None, status='done'):
    pages = [dict(page_no=i + 1, text=t, status=status) for i, t in enumerate(texts)]
    doc = dict(name='样张.pdf', category='测试', review_status='pending')
    return read(ex.build(doc, pages, warnings or [[] for _ in pages], bank, '2026-12-21 10:00:00'))


class Typing(unittest.TestCase):
    def test_numbers_dates_and_codes(self):
        day = datetime.date(2024, 5, 1)
        for text, label, value, form in (
                ('1,234.50', '', Decimal('1234.50'), '#,##0.00'), ('(1,234.50)', '', Decimal('-1234.50'), '#,##0.00;(#,##0.00)'),
                ('－0.5', '', Decimal('-0.5'), '0.0'), ('12.5%', '', Decimal('0.125'), '0.0%'),
                ('￥1,000', '', Decimal('1000'), '"￥"#,##0'), ('500', '账户余额', Decimal(500), '0'),
                ('1234', '2023年12月31日 期末余额 货币资金', Decimal(1234), '0'),
                ('2024-05-01', '', day, 'yyyy-mm-dd'), ('2024年5月1日', '', day, 'yyyy-mm-dd'), ('20240501', '交易日期', day, 'yyyy-mm-dd'),
                ('0012', '', '0012', None), ('331631440', '流水号', '331631440', None), ('100000', '邮编', '100000', None),
                ('6222021234567890123', '金额', '6222021234567890123', None), ('123456789012345.67', '', '123456789012345.67', None),
                ('1,23.00', '', '1,23.00', None), ('(1)', '', '(1)', None), ('2024-13-01', '', '2024-13-01', None),
                ('1899-05-01', '', '1899-05-01', None), ('=1+1', '', '=1+1', None), ('-', '', '-', None)):
            with self.subTest(text=text, label=label):
                cell = ex.typed(text, label)
                self.assertEqual((cell.value, cell.fmt), (value, form))


class Tables(unittest.TestCase):
    def test_markdown_and_outside_text(self):
        found, outside = ex.tables('# 标题\n| 项目 | 金额 |\n|---|---|\n| **合计** | 1.00 |\n| a\\|b | 2<br>3 | 多 |\n结尾\nA | B')
        self.assertEqual(found[0]['rows'], [['项目', '金额', ''], ['合计', '1.00', ''], ['a|b', '2\n3', '多']])
        self.assertEqual((found[0]['title'], outside), ('标题', ['标题', '结尾', 'A | B']))

    def test_html_spans_become_merges(self):
        found, _ = ex.tables('<table><tr><td rowspan="2">项目</td><td colspan="2">金额</td></tr><tr><td>期末</td><td>期初</td></tr>'
                             '<tr><td rowspan="9">甲&amp;乙</td><td>1.00</td><td></td></tr></table>')
        table = found[0]
        self.assertEqual(table['rows'], [['项目', '金额', ''], ['', '期末', '期初'], ['甲&乙', '1.00', '']])
        self.assertEqual(table['merges'], [(0, 0, 1, 0), (0, 1, 0, 2)])
        self.assertEqual(ex._head_rows(table), 2)

    def test_overlapping_merges_are_dropped(self):
        self.assertEqual(ex._separate([(0, 0, 1, 1), (1, 1, 2, 2), (3, 0, 3, 1)]), [(0, 0, 1, 1), (3, 0, 3, 1)])


class Workbook(unittest.TestCase):
    def test_each_table_has_a_sheet_and_an_index(self):
        table = '| 项目 | 期末余额 |\n|---|---|\n| 货币资金 | 1,000.00 |\n'
        book = build('资产负债表\n' + table + '\n附注\n' + table, '| 证件号码 | 0012 |\n|---|---|\n| 姓名 | =cmd |\n')
        self.assertEqual([n for n in book if n[0] != '_'], ['目录', '第1页-1', '第1页-2', '第2页', '表格外文字', '说明'])
        self.assertEqual(book['第1页-1']['B2'][:3], ('n', '1000.00', '#,##0.00'))
        self.assertEqual((book['目录']['A2'][1], book['目录']['C2'][1]), ('第1页-1', '资产负债表'))
        self.assertEqual(book['第2页']['B2'][:2], ('s', '=cmd'))
        link = book['_parts']['xl/worksheets/sheet1.xml'].find('.//m:hyperlink', NS)
        self.assertEqual(link.get('location'), "'第1页-1'!A1")

    def test_warned_items_are_shaded_by_exact_name(self):
        table = '| 项目 | 期末 |\n|---|---|\n| 流动负债合计 | 1.00 |\n| 负债合计 | 2.00 |\n'
        book = build(table, warnings=[[dict(code='check_financial', message='第 1 页：流动负债合计期末 1.00 ≠ 3.00')]])
        self.assertEqual([book['第1页'][c][3] > 0 for c in ('A2', 'B2', 'A3', 'B3')], [True, True, False, False])
        self.assertEqual((book['核验提示']['A2'][1], book['核验提示']['B2'][1]), ('1', '流动负债合计期末 1.00 ≠ 3.00'))

    def test_text_only_and_empty_material(self):
        self.assertEqual(list(build('第一行\n第二行'))[:2], ['全文', '说明'])
        book = build('', status='failed')
        self.assertEqual((list(book)[0], book['说明']['B5'][1]), ('说明', '第 1 页识别失败'))

    def test_statement_is_one_typed_sheet(self):
        head = '| 日期 | 摘要 | 流水号 | 收入 | 支出 | 余额 |\n|---|---|---|---|---|---|\n'
        book = build(head + '| 20240501 | 转入 | 0012 | 100.00 |  | 600.00 |\n', '| 20240502 | 消费 | 13 |  | 50.00 | 540.00 |\n', bank=True)
        self.assertEqual([n for n in book if n[0] != '_'], ['流水明细', '说明'])
        sheet = book['流水明细']
        serial = str((datetime.date(2024, 5, 1) - datetime.date(1899, 12, 30)).days)
        self.assertEqual((sheet['B2'][:3], sheet['E2'][:3], sheet['H2'][:2]),
                         (('n', serial, 'yyyy-mm-dd'), ('n', '100.00', '#,##0.00'), ('s', '0012')))
        self.assertEqual((sheet['A2'][3], sheet['A3'][3] > 0), (0, True))      # 余额不连续的一行加底色
        self.assertIn('支出合计', [v[1] for v in book['说明'].values()])
        names = book['_parts']['xl/workbook.xml'].find('.//m:definedName', NS)
        self.assertEqual(names.text, "'流水明细'!$A$1:$I$3")

    def test_statement_without_transactions_falls_back_to_tables(self):
        self.assertIn('第1页', build('| 户名 | 某某 |\n|---|---|\n| 账号 | 0012 |', bank=True))

    def test_illegal_characters_and_long_or_repeated_names(self):
        used = set()
        self.assertEqual(workbook.sheet_name('a/b:c', used), 'a b c')
        self.assertEqual(workbook.sheet_name('A b c', used), 'A b c(2)')
        self.assertEqual(len(workbook.sheet_name('长' * 40, used)), 31)
        book = read(workbook.write([dict(name='x', rows=[[Cell('a\x00\x0b<&_x0041_'), Cell('é' * 40000)]])]))
        self.assertEqual((book['x']['A1'][1], len(book['x']['B1'][1])), ('a<&_x005F_x0041_', 32767))
        self.assertEqual([workbook.column_name(i) for i in (0, 25, 26, 701, 702)], ['A', 'Z', 'AA', 'ZZ', 'AAA'])


class Endpoint(unittest.TestCase):
    def test_permission_and_content(self):
        test_model_concurrency.ModelConcurrencyTests.setUp(self)
        docs = Documents(self.db, self.worker)
        self.db.execute('UPDATE documents SET strategy=? WHERE id=1', (json.dumps(dict(code='bank_statement')),))
        self.db.execute("UPDATE pages SET status='done',text=? WHERE id=1",
                        ('| 日期 | 摘要 | 金额 | 余额 |\n|---|---|---|---|\n| 20240501 | 转入 | 100.00 | 600.00 |\n',))
        self.assertTrue(route_exists('GET', '/api/documents/1/workbook'))
        self.assertIn('流水明细', read(docs.workbook(1, dict(id=1, role='operator'))))
        with self.assertRaises(ServiceError) as caught:
            docs.workbook(1, dict(id=2, role='operator'))
        self.assertEqual(caught.exception.code, 'NOT_FOUND')


if __name__ == '__main__':
    unittest.main()
