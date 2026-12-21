"""契约修订 32：银行流水跨页合并。交易数据全部自造。"""
import json
import unittest

import test_model_concurrency
from server import ledger
from server.api import route_exists
from server.documents import Documents
from server.ocr_client import ServiceError

HEAD = '| 日期时间 | 流水号 | 摘要 | 交易金额 | 本次余额 | 网点 |\n| --- | --- | --- | --- | --- | --- |\n'
SUB = '|  | 对方账号户名/附言 |  |  |  |  |\n'


def page(text, n=1, status='done'):
    return dict(page_no=n, text=text, status=status)


def column(result, name):
    index = result['columns'].index(name)
    return [row[index] for row in result['rows']]


class Merge(unittest.TestCase):
    def test_markdown_pages_share_header_and_attach_continuation(self):
        first = (HEAD + SUB +
                 '| 20240501 101500 | 1001 | 转入 | 100.00 | 600.00 | 9001 |\n'
                 '|  | 6200000000000001 张三 |  |  |  |  |\n'
                 '| 20240502 090000 | 1002 | 消费 | -50.00 | 550.00 | 9001 |\n')
        second = ('| 20240503 120000 | 1003 | 消费 | -30.00 | 520.00 | 9002 |\n'
                  '|  | 某某商户 | 扫码 |  |  |  |\n')
        result = ledger.merge([page(first, 1), page(second, 2)])
        self.assertEqual(result['columns'], ['页码', '交易日期', '交易时间', '摘要', '收入', '支出', '余额',
                                             '对方账号户名/附言', '流水号', '网点', '核对说明'])
        self.assertEqual(column(result, '交易日期'), ['2024-05-01', '2024-05-02', '2024-05-03'])
        self.assertEqual(column(result, '交易时间'), ['10:15:00', '09:00:00', '12:00:00'])
        self.assertEqual(column(result, '收入'), ['100.00', '', ''])
        self.assertEqual(column(result, '支出'), ['', '50.00', '30.00'])
        self.assertEqual(column(result, '对方账号户名/附言'), ['6200000000000001 张三', '', '某某商户 扫码'])
        self.assertEqual(column(result, '核对说明'), ['', '余额连续', '余额连续'])
        summary = result['summary']
        self.assertEqual((summary['count'], summary['income_total'], summary['expense_total'],
                          summary['opening'], summary['closing']), (3, '100.00', '80.00', '500.00', '520.00'))

    def test_html_table_and_separate_income_expense_columns(self):
        text = ('<table><tr><td>交易日期</td><td>摘要</td><td>收入金额</td><td>支出金额</td><td>账户余额</td>'
                '<td>对方户名</td></tr>'
                '<tr><td>2024-05-01</td><td>工资</td><td>1,000.00</td><td></td><td>1,500.00</td><td>某公司</td></tr>'
                '<tr><td>2024/5/2</td><td>取现</td><td></td><td>200.00</td><td>1,300.00</td><td></td></tr></table>')
        result = ledger.merge([page(text)])
        self.assertIn('对方信息', result['columns'])
        self.assertEqual(column(result, '交易日期'), ['2024-05-01', '2024-05-02'])
        self.assertEqual(column(result, '收入'), ['1000.00', ''])
        self.assertEqual(column(result, '支出'), ['', '200.00'])
        self.assertEqual(column(result, '对方信息'), ['某公司', ''])
        self.assertEqual(result['summary']['breaks'], [])

    def test_balance_break_is_reported_with_expected_value(self):
        text = HEAD + ('| 20240501 101500 | 1 | 转入 | 100.00 | 600.00 | 1 |\n'
                       '| 20240502 101500 | 2 | 消费 | -50.00 | 552.00 | 1 |\n')
        result = ledger.merge([page(text)])
        self.assertEqual(column(result, '核对说明')[1], '余额不连续，应为 550.00')
        self.assertEqual(result['summary']['breaks'][0]['expected'], '550.00')

    def test_truncated_dates_are_completed_from_neighbours(self):
        text = HEAD + ('| 20240129 101500 | 1 | 转入 | 100.00 | 600.00 | 1 |\n'
                       '| 240130 090000 | 2 | 消费 | -50.00 | 550.00 | 1 |\n'
                       '| 40131 090000 | 3 | 消费 | -50.00 | 500.00 | 1 |\n')
        result = ledger.merge([page(text)])
        self.assertEqual(column(result, '交易日期'), ['2024-01-29', '2024-01-30', '2024-01-31'])
        self.assertIn('日期按前后补全（原为 240130）', column(result, '核对说明')[1])

    def test_short_number_without_time_needs_mapped_amount_and_balance(self):
        text = HEAD + '| 00022 | 序号行 | 10.00 | 20.00 |  |  |\n'
        self.assertEqual(ledger.merge([page(text)])['summary']['count'], 0)
        # 截边后只剩 6 位日期、本身又没有时间的短信费行要保留，否则余额链断开。
        text = HEAD + ('| 20240129 101500 | 1 | 转入 | 100.00 | 600.00 | 1 |\n'
                       '| 240130 | 2 | 短信费 | -2.00 | 598.00 | 1 |\n'
                       '| 240130 090000 | 3 | 消费 | -8.00 | 590.00 | 1 |\n')
        result = ledger.merge([page(text)])
        self.assertEqual(column(result, '交易日期'), ['2024-01-29', '2024-01-30', '2024-01-30'])
        self.assertEqual(result['summary']['breaks'], [])

    def test_plain_text_rows_fall_back_to_first_two_amounts(self):
        text = ('20240501 113000 123456789 转入 10.00 110.00 500001 IBPS\n'
                '20240502 223456789 短信费 -2.00 108.00 500002\n')
        result = ledger.merge([page(text)])
        self.assertEqual(column(result, '交易时间'), ['11:30:00', ''])
        self.assertEqual(column(result, '余额'), ['110.00', '108.00'])
        self.assertEqual(column(result, '核对说明'), ['', '余额连续'])

    def test_page_gap_and_failed_page_reset_balance_chain(self):
        one = HEAD + '| 20240501 101500 | 1 | 转入 | 100.00 | 600.00 | 1 |\n'
        three = HEAD + '| 20240503 101500 | 3 | 消费 | -1.00 | 10.00 | 1 |\n'
        result = ledger.merge([page(one, 1), page(three, 3)])
        self.assertEqual(column(result, '核对说明'), ['', '与上一笔之间有缺页，余额未核对'])

    def test_plain_page_with_truncated_dates_one_line_per_row(self):
        first = HEAD + '| 20240129 101500 | 100000001 | 转入 | 100.00 | 600.00 | 509999 |\n'
        second = ('240130 090000 100000002 消费 -50.00 550.00 509999\n某某商户 扫码\n'
                  '240130 100000003 短信费 -2.00 548.00 509999\n')
        result = ledger.merge([page(first, 1), page(second, 2)])
        self.assertEqual(column(result, '交易日期'), ['2024-01-29', '2024-01-30', '2024-01-30'])
        self.assertEqual(column(result, '摘要'), ['转入', '消费', '短信费'])
        self.assertEqual(column(result, '网点'), ['509999'] * 3)
        self.assertEqual(column(result, '附言及对方信息'), ['', '某某商户 扫码', ''])
        self.assertEqual((result['summary']['breaks'], result['summary']['issues']), ([], []))

    def test_plain_page_with_one_field_per_line(self):
        first = HEAD + '| 20240129 101500 | 100000001 | 转入 | 100.00 | 600.00 | 509999 |\n'
        second = ('240130 090000\n100000002\n消费\n-50.00\n550.00\n509999\n某某商户\n'
                  '240131 090000\n100000003\n消费\n-20.00\n530.00\n509999\n')
        result = ledger.merge([page(first, 1), page(second, 2)])
        self.assertEqual(column(result, '余额'), ['600.00', '550.00', '530.00'])
        self.assertEqual(column(result, '网点'), ['509999'] * 3)
        self.assertEqual(column(result, '附言及对方信息'), ['', '某某商户', ''])

    def test_plain_row_missing_a_cell_is_not_read_by_shifted_columns(self):
        text = HEAD + '20240130 090000 100000002 -50.00 550.00 509999\n'
        result = ledger.merge([page(text)])
        self.assertEqual((column(result, '支出'), column(result, '余额')), (['50.00'], ['550.00']))

    def test_pages_without_rows_or_with_wrong_count_are_reported(self):
        row = '| 2024050{0} 101500 | {0} | 转入 | 1.00 | {0}.00 | 1 |\n'
        total = '本页支出笔数：0\n本页收入笔数：{}\n'
        result = ledger.merge([page(total.format(1) + HEAD + row.format(1), 1), page('无法辨认', 2),
                               page(total.format(2) + HEAD + row.format(3), 3), page('空白', 4)])
        self.assertEqual([(i['page'], i['message']) for i in result['summary']['issues']],
                         [(2, '没有取出交易'), (3, '取出 1 笔，页眉为 2 笔'), (4, '没有取出交易')])
        self.assertEqual(column(result, '核对说明')[1],
                         '与上一笔之间有缺页，余额未核对；第 2 页没有取出交易；第 3 页取出 1 笔，页眉为 2 笔')

    def test_zero_amount_row_may_be_left_out_of_header_count(self):
        text = ('本页支出笔数：0\n本页收入笔数：1\n' + HEAD + '| 20240501 101500 | 1 | 结息 | 5.00 | 105.00 | 1 |\n'
                '| 20240501 101500 | 1 | 利息税 | 0.00 | 105.00 | 1 |\n')
        self.assertEqual(ledger.merge([page(text)])['summary']['issues'], [])

    def test_repeated_row_at_page_start_is_dropped(self):
        row = '| 20240501 101500 | 1 | 转入 | 100.00 | 600.00 | 1 |\n'
        result = ledger.merge([page(HEAD + row, 1), page(row, 2)])
        self.assertEqual((result['summary']['count'], result['summary']['duplicates']), (1, 1))

    def test_summary_lines_are_not_headers(self):
        text = ('本页支出笔数：1\n本页收入算数合计：0.00\n' + HEAD +
                '| 20240501 101500 | 1 | 消费 | -1.00 | 9.00 | 1 |\n')
        self.assertEqual(ledger.merge([page(text)])['summary']['count'], 1)


class Endpoint(unittest.TestCase):
    def setUp(self):
        test_model_concurrency.ModelConcurrencyTests.setUp(self)
        self.docs = Documents(self.db, self.worker)
        self.db.execute("UPDATE pages SET status='done',text=? WHERE id=1",
                        (HEAD + '| 20240501 101500 | 1 | 转入 | 100.00 | 600.00 | 1 |\n',))

    def doc(self):
        return self.db.one('SELECT * FROM documents WHERE id=1')

    def test_route_and_category_gate(self):
        self.assertTrue(route_exists('GET', '/api/documents/1/ledger'))
        with self.assertRaises(ServiceError) as caught:
            self.docs.ledger(self.doc())
        self.assertEqual(caught.exception.code, 'NOT_SUPPORTED')
        self.db.execute('UPDATE documents SET strategy=? WHERE id=1', (json.dumps(dict(code='bank_statement')),))
        self.assertEqual(self.docs.ledger(self.doc())['summary']['count'], 1)


if __name__ == '__main__':
    unittest.main()
