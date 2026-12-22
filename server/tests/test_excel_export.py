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


STATEMENT = '| 日期 | 摘要 | 收入 | 支出 | 余额 |{0}\n|---|---|---|---|---|{1}\n'


def merged(*materials):
    """materials：(文件名, 是否流水, 各页正文…)。"""
    items = ex.collect([(dict(id=i, name=name, category='测试', review_status='pending'),
                         [dict(page_no=n, text=t, status='done') for n, t in enumerate(texts, 1)], [[] for _ in texts], bank)
                        for i, (name, bank, *texts) in enumerate(materials, 1)])
    return items, read(ex.build_merged(items, '2026-12-21 10:00:00'))


class Merged(unittest.TestCase):
    def test_statements_share_one_sheet_with_aligned_columns(self):
        head = STATEMENT.format('', '')
        items, book = merged(
            ('甲.pdf', True, STATEMENT.format(' 流水号 |', '---|') + '| 20240501 | 转入 | 100.00 |  | 600.00 | 0012 |\n'),
            ('乙.pdf', True, head + '| 20240501 | 转入 | 100.00 |  | 600.00 |\n| 20240502 | 消费 |  | 50.00 | 550.00 |\n'),
            ('表.pdf', False, '标题\n| 项目 | 金额 |\n|---|---|\n| 合计 | 1.00 |\n'))
        self.assertEqual([n for n in book if n[0] != '_'], ['材料清单', '账户汇总', '流水汇总', '3.表 第1页', '表格外文字'])
        sheet = book['流水汇总']
        titles = [sheet[c + '1'][1] for c in 'ABCDEFGHIJKLM']
        self.assertEqual(titles, ['来源文件', '户名', '账号', '页码', '交易日期', '交易时间', '摘要', '收入', '支出', '余额', '流水号', '核对说明', '重复提示'])
        self.assertEqual((sheet['A2'][1], sheet['K2'][:2], sheet['A3'][1]), ('甲.pdf', ('s', '0012'), '乙.pdf'))
        self.assertEqual(sheet['H3'][:3], ('n', '100.00', '#,##0.00'))
        # 重复的只标后一份，前一份和不重复的不标；一笔都不删。
        self.assertEqual((sheet['M3'][1], sheet['A3'][3] > 0), ('疑似与“甲.pdf”第 1 页重复', True))
        self.assertEqual(('M2' in sheet, 'M4' in sheet, sheet['A2'][3], sheet['A4'][1]), (False, False, 0, '乙.pdf'))
        materials = book['材料清单']
        self.assertEqual([materials[c + '3'][1] for c in 'ABEHIP'], ['2', '乙.pdf', '未核对', '流水汇总', '2', '1'])
        self.assertEqual(materials['H4'][1], '3.表 第1页')
        self.assertEqual([(d['id'], d['transactions'], d['repeats']) for d in ex.merge_summary(items)['documents']],
                         [(1, 1, 0), (2, 2, 1), (3, 0, 0)])

    def test_time_must_match_when_both_have_it_and_balance_is_per_material(self):
        row = '| 日期 | 时间 | 摘要 | 收入 | 支出 | 余额 |\n|---|---|---|---|---|---|\n| 20240501 | {} | 转入 | 100.00 |  | {} |\n'
        items, book = merged(('甲.pdf', True, row.format('10:00:00', '600.00')), ('乙.pdf', True, row.format('11:00:00', '600.00')),
                             ('丙.pdf', True, row.format('10:00:00', '900.00')), ('丁.pdf', True, row.format('', '600.00')))
        self.assertEqual([len(i['repeats']) for i in items], [0, 0, 0, 1])
        notes = [v[1] for k, v in book['流水汇总'].items()]
        self.assertFalse([n for n in notes if '余额不连续' in n])      # 不同材料之间不接余额

    def test_accounts_are_grouped_and_checked_for_gaps(self):
        def text(number, period, day, balance, name='甲公司'):
            return '账号：{}  户名：{}\n起止日期：{}\n'.format(number, name, period) + STATEMENT.format('', '') + \
                '| {} | 转入 | 100.00 |  | {} |\n'.format(day, balance)
        items, book = merged(
            ('三月.pdf', True, text('6222000011112222', '20240301-20240331', '20240305', '900.00')),
            ('一月.pdf', True, text('6222000011112222', '20240101-20240131', '20240105', '600.00')),
            ('二月.pdf', True, text('622200******2222', '20240201-20240229', '20240205', '700.00', '乙公司')),
            ('另一户.pdf', True, text('6222000099998888', '20240101-20240131', '20240105', '100.00')),
            ('无账号.pdf', True, STATEMENT.format('', '') + '| 20240105 | 转入 | 7.00 |  | 7.00 |\n'))
        accounts = ex.merge_summary(items)['accounts']
        self.assertEqual([(a['number'], a['documents']) for a in accounts],
                         [('6222000011112222', [2, 3, 1]), ('6222000099998888', [4]), ('', [5])])
        notes = accounts[0]['notes']
        self.assertEqual(len(notes), 2)
        self.assertIn('户名为“乙公司”', notes[0])
        self.assertIn('“二月.pdf”期末（2024-02-29）余额 700.00，“三月.pdf”期初（2024-03-01）余额 800.00', notes[1])
        sheet = book['账户汇总']
        self.assertEqual([sheet[c + '2'][1] for c in 'ABEFIJLM'],
                         ['甲公司', '6222000011112222', '3', '一月.pdf、二月.pdf、三月.pdf', '500.00', '300.00', '900.00', '3'])
        self.assertEqual((sheet['B2'][0], sheet['B4'][1], sheet['N2'][3] > 0), ('s', '未识别', True))

    def test_repeated_upload_is_counted_once_per_account(self):
        text = '账号：6222000011112222\n' + STATEMENT.format('', '') + '| 20240105 | 转入 | 100.00 |  | 600.00 |\n'
        _, book = merged(('甲.pdf', True, text), ('乙.pdf', True, text))
        sheet = book['账户汇总']
        self.assertEqual((sheet['J2'][1], sheet['M2'][1], sheet['N2'][1]), ('100.00', '1', '“甲.pdf”与“乙.pdf”日期有重叠'))

    def test_repeats_in_another_account_still_count(self):
        row = STATEMENT.format('', '') + '| 20240105 | 转入 | 100.00 |  | 600.00 |\n'
        _, book = merged(('甲.pdf', True, row), ('乙.pdf', True, '账号：6222000011112222\n' + row))
        sheet = book['账户汇总']
        self.assertEqual((sheet['J3'][1], sheet['M3'][1], 'N3' in sheet), ('100.00', '1', False))

    def test_account_totals_must_reconcile(self):
        row = '账号：6222000011112222\n' + STATEMENT.format('', '') + '| 20240105 | 转入 | 100.00 |  | 600.00 |\n| 20240106 | 转入 | {} |  | 650.00 |\n'
        items, _ = merged(('甲.pdf', True, row.format('50.00')), ('乙.pdf', True, row.format('55.00')))
        self.assertIn('不等于期末余额', ex.merge_summary(items)['accounts'][0]['notes'][-1])

    def test_same_and_long_names_stay_distinct(self):
        table = '| 项目 | 金额 |\n|---|---|\n| 合计 | 1.00 |\n'
        items, book = merged(('报表' * 20 + '.pdf', False, table + '\n文字\n' + table), ('报表' * 20 + '.pdf', False, table), ('空.pdf', False, ''))
        names = [n for n in book if n[0] in '12']
        self.assertEqual([n[-5:] for n in names], ['第1页-1', '第1页-2', '报 第1页'])
        self.assertTrue(all(len(n) <= 31 for n in names))
        self.assertTrue(items[1]['label'].endswith('（序号 2）'))
        self.assertEqual(book['材料清单']['H4'][1], '无内容')
        for part, name in (('sheet1', '材料清单'), ('sheet2', '表格目录')):
            for link in book['_parts']['xl/worksheets/{}.xml'.format(part)].iterfind('.//m:hyperlink', NS):
                self.assertIn(link.get('location')[1:-4], book, name)


class MergedEndpoint(unittest.TestCase):
    def test_rules_and_registration(self):
        test_model_concurrency.ModelConcurrencyTests.setUp(self)
        docs, user = Documents(self.db, self.worker), dict(id=1, role='operator')
        ids = [row['id'] for row in self.db.query('SELECT id FROM documents ORDER BY id')][:1]
        doc = self.db.one('SELECT * FROM documents WHERE id=?', (ids[0],))
        columns = [c for c in doc if c != 'id' and doc[c] is not None]
        ids.append(self.db.execute('INSERT INTO documents({}) VALUES({})'.format(','.join(columns), ','.join('?' * len(columns))),
                                   tuple(doc[c] for c in columns)).lastrowid)
        page = self.db.one('SELECT * FROM pages WHERE document_id=?', (ids[0],))
        columns = [c for c in page if c != 'id' and page[c] is not None]
        page['document_id'] = ids[1]
        self.db.execute('INSERT INTO pages({}) VALUES({})'.format(','.join(columns), ','.join('?' * len(columns))),
                        tuple(page[c] for c in columns))
        self.db.execute("UPDATE pages SET status='done',text='正文'")

        def code(chosen, who=user):
            with self.assertRaises(ServiceError) as caught:
                docs.merged_workbook(chosen, who)
            return caught.exception.code
        self.assertIn('表格外文字', read(docs.merged_workbook(ids, user)))
        self.assertEqual([d['id'] for d in docs.merge_check(ids[::-1], user)['documents']], ids[::-1])
        self.assertEqual((code(ids[:1]), code([ids[0]] * 2), code(ids, dict(id=2, role='operator')), code([ids[0], 99999])),
                         ('BAD_REQUEST', 'BAD_REQUEST', 'NOT_FOUND', 'NOT_FOUND'))
        self.assertEqual(code(list(range(1, 200))), 'TOO_LARGE')
        self.db.execute("UPDATE pages SET status='queued' WHERE document_id=?", (ids[1],))
        self.assertEqual(code(ids), 'NOT_READY')
        for method, path in (('GET', 'merge'), ('GET', 'workbook'), ('POST', 'export')):
            self.assertTrue(route_exists(method, '/api/documents/' + path))


if __name__ == '__main__':
    unittest.main()
