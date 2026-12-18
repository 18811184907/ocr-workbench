"""契约修订 31：明细加总、现金流量表勾稽与跨报表提示。只使用虚构报表，覆盖纯文本、单栏表格、左右并排表格等不同版式。"""
import unittest

from test_crosscheck import page
from server import checks


def run(*texts):
    return checks.evaluate([page(t, n) for n, t in enumerate(texts, 1)], False, financial=True)


def codes(results, code):
    return [w['message'] for group in results for w in group if w['code'] == code]


PLAIN = """资产负债表
流动资产：
货币资金 100.00 80.00
应收账款 50.00 40.00
存货 30.00 20.00
流动资产合计 180.00 140.00
非流动资产：
固定资产 70.00 60.00
无形资产 30.00 20.00
非流动资产合计 100.00 80.00"""


class Footing(unittest.TestCase):
    def test_plain_text_passes(self):
        self.assertEqual(codes(run(PLAIN), 'check_footing'), [])

    def test_plain_text_mismatch_reports_difference(self):
        text = PLAIN.replace('存货 30.00 20.00', '存货 39.00 20.00')
        self.assertEqual(codes(run(text), 'check_footing'),
                         ['第 1 页：流动资产合计期末：明细之和 189.00 ≠ 180.00（差 9.00），请核对明细金额或是否漏行'])

    def test_markdown_single_column_with_row_numbers_and_dashes(self):
        text = ('| 项目 | 行次 | 期末余额 | 期初余额 |\n| --- | --- | --- | --- |\n'
                '| 流动负债： | | | |\n| 短期借款 | 1 | 1,000.00 | — |\n| 应付账款 | 2 | 250.50 | 300.00 |\n'
                '| 应交税费 | 3 | - | 50.00 |\n| 流动负债合计 | 4 | 1,250.50 | 350.00 |')
        self.assertEqual(codes(run(text), 'check_footing'), [])
        wrong = text.replace('| 1,250.50 |', '| 1,205.50 |')
        self.assertEqual(len(codes(run(wrong), 'check_footing')), 1)

    def test_side_by_side_columns_checked_separately(self):
        rows = [('流动资产：', '', '', '流动负债：', '', ''),
                ('货币资金', '10.00', '9.00', '短期借款', '5.00', '4.00'),
                ('存货', '20.00', '11.00', '应付账款', '6.00', '6.00'),
                ('流动资产合计', '30.00', '20.00', '流动负债合计', '12.00', '10.00')]
        text = '| 项目 | 期末 | 期初 | 项目 | 期末 | 期初 |\n|---|---|---|---|---|---|\n' + '\n'.join(
            '| ' + ' | '.join(r) + ' |' for r in rows)
        # 左栏相符；右栏期末 5+6≠12，只报右栏。
        self.assertEqual(codes(run(text), 'check_footing'),
                         ['第 1 页：流动负债合计期末：明细之和 11.00 ≠ 12.00（差 -1.00），请核对明细金额或是否漏行'])

    def test_marked_sub_items_excluded(self):
        text = PLAIN.replace('无形资产 30.00 20.00', '无形资产 30.00 20.00\n其中：土地使用权 25.00 15.00')
        self.assertEqual(codes(run(text), 'check_footing'), [])

    def test_unmarked_detail_after_sub_row_excluded(self):
        # “其中：”下一行是未标注的下属明细（如“△一般风险准备”下的子项），剔除后相符即不报。
        text = PLAIN.replace('应收账款 50.00 40.00', '应收账款 50.00 40.00\n其中：关联方 12.00 10.00\n第三方 38.00 30.00')
        self.assertEqual(codes(run(text), 'check_footing'), [])

    def test_no_segment_start_skips(self):
        # 合计跨页、本页找不到段首时不核，避免误报。
        text = '资产负债表\n存货 30.00 20.00\n预付款项 1.00 1.00\n流动资产合计 999.00 888.00'
        self.assertEqual(codes(run(text), 'check_footing'), [])

    def test_single_detail_skips(self):
        text = '资产负债表\n流动资产：\n货币资金 100.00 80.00\n流动资产合计 120.00 80.00'
        self.assertEqual(codes(run(text), 'check_footing'), [])

    def test_cash_flow_subtotals(self):
        text = """现金流量表
经营活动产生的现金流量：
销售商品、提供劳务收到的现金 100.00 90.00
收到其他与经营活动有关的现金 20.00 10.00
经营活动现金流入小计 120.00 100.00
购买商品、接受劳务支付的现金 60.00 50.00
支付给职工以及为职工支付的现金 30.00 20.00
经营活动现金流出小计 91.00 70.00"""
        self.assertEqual(codes(run(text), 'check_footing'),
                         ['第 1 页：经营活动现金流出小计期末：明细之和 90.00 ≠ 91.00（差 -1.00），请核对明细金额或是否漏行'])


CASH = """现金流量表
经营活动产生的现金流量净额 50.00 40.00
投资活动产生的现金流量净额 -20.00 -10.00
筹资活动产生的现金流量净额 10.00 5.00
{fx}现金及现金等价物净增加额 {increase} 35.00
期初现金及现金等价物余额 100.00 65.00
期末现金及现金等价物余额 {ending} 100.00"""


class CashRules(unittest.TestCase):
    def test_increase_and_ending_balance_pass(self):
        text = CASH.format(fx='', increase='40.00', ending='140.00')
        self.assertEqual(codes(run(text), 'check_financial'), [])
        self.assertEqual(checks.financial_score(text)['failed'], 0)

    def test_increase_mismatch(self):
        messages = codes(run(CASH.format(fx='', increase='41.00', ending='141.00')), 'check_financial')
        self.assertTrue(any('现金及现金等价物净增加额' in m for m in messages), messages)

    def test_exchange_effect_included_when_present(self):
        text = CASH.format(fx='汇率变动对现金及现金等价物的影响 2.00 0.00\n', increase='42.00', ending='142.00')
        self.assertEqual(codes(run(text), 'check_financial'), [])

    def test_ending_balance_mismatch(self):
        messages = codes(run(CASH.format(fx='', increase='40.00', ending='150.00')), 'check_financial')
        self.assertTrue(any('期末现金及现金等价物余额' in m for m in messages), messages)


class Cross(unittest.TestCase):
    BALANCE = '资产负债表\n货币资金 {cash} 80.00'
    FLOW = '现金流量表\n期末现金及现金等价物余额 {cash} 70.00'

    def test_one_digit_apart_is_flagged_on_cash_flow_page(self):
        results = run(self.BALANCE.format(cash='1,234,567.89'), self.FLOW.format(cash='1,234,587.89'))
        self.assertEqual(results[0], [w for w in results[0] if w['code'] != 'check_cross'])
        self.assertEqual([w['message'] for w in results[1] if w['code'] == 'check_cross'],
                         ['第 1 页、第 2 页：资产负债表货币资金期末 1,234,567.89 与现金流量表期末现金及现金等价物余额 '
                          '1,234,587.89 只差一位数字，疑似识别错误，请对照原件'])

    def test_equal_or_far_apart_not_flagged(self):
        for flow in ('1,234,567.89', '1,000,000.00', '234,567.89'):
            results = run(self.BALANCE.format(cash='1,234,567.89'), self.FLOW.format(cash=flow))
            self.assertEqual(codes(results, 'check_cross'), [], flow)

    def test_one_side_missing(self):
        self.assertEqual(codes(run(self.BALANCE.format(cash='10.00')), 'check_cross'), [])

    def test_one_digit_helper(self):
        from decimal import Decimal
        self.assertTrue(checks._one_digit_apart(Decimal('10.05'), Decimal('10.06')))
        self.assertFalse(checks._one_digit_apart(Decimal('10.05'), Decimal('10.60')))
        self.assertFalse(checks._one_digit_apart(Decimal('9.99'), Decimal('19.99')))


if __name__ == '__main__':
    unittest.main()
