"""契约修订 45：流水账户信息提取。户名、账号全部自造。"""
import unittest

import test_model_concurrency      # noqa: F401  设置导入路径
from server import account, ledger

ROW = '\n| 日期 | 摘要 | 金额 | 余额 |\n|---|---|---|---|\n| 20240105 | 转入 | 100.00 | 600.00 |\n'


def read(*texts):
    return account.extract([dict(page_no=i, text=text) for i, text in enumerate(texts, 1)])


def known(text):
    return {key: value for key, value in read(text).items() if value}


class Extract(unittest.TestCase):
    def test_layouts(self):
        period = dict(start='2024-01-01', end='2024-03-31')
        for text, expected in (
                ('账号：6222000011112222333  户名：张三  序号：001  币种：人民币\n起止日期：20240101-20240331',
                 dict(number='6222000011112222333', name='张三', currency='人民币', **period)),
                ('币种：人民币钞汇标志：现钞\n户 名：某某科技有限公司\n账 号：1234 5678 9012 3456',
                 dict(currency='人民币', name='某某科技有限公司', number='1234567890123456')),
                ('| 户名 | 李** | **账号** | 622200******3333 |\n|---|---|---|---|\n| 开户行 | 样例银行某支行 | 币种 | CNY |',
                 dict(name='李**', number='622200******3333', bank='样例银行某支行', currency='人民币')),
                ('| 客户名称 | 账号 | 币种 |\n|---|---|---|\n| 王五 | 12345678901 | 美元 |',
                 dict(name='王五', number='12345678901', currency='美元')),
                ('账号\n12345678901234\n户名\n赵六\n起始日期：2024-01-01 截止日期：2024-03-31',
                 dict(number='12345678901234', name='赵六', **period)),
                ('户名：张三账号：6222000011112222333', dict(name='张三', number='6222000011112222333')),
                ('样例银行对账单\n2024年1月1日至2024年3月31日', dict(issuer='样例银行', **period))):
            with self.subTest(text=text):
                self.assertEqual(known(text + ROW), expected)

    def test_blank_labels_and_counterparty_are_not_taken(self):
        self.assertEqual(known('账号\n户名\n止日期：20240101-20240331\n（印章）某某专用章' + ROW),
                         dict(start='2024-01-01', end='2024-03-31'))
        self.assertEqual(known('户名：___\n账号：___\n对方账号：6222000011112222333 对方户名：张三' + ROW), {})
        self.assertEqual(known(ROW + '\n账号：6222000011112222333 户名：张三'), {})      # 明细之后的不读

    def test_majority_wins_and_others_are_reported(self):
        page = '账号：{}  户名：张三\n起止日期：20240101-20240331' + ROW
        found = read(page.format('6222000011112222'), page.format('6222000011112228'), page.format('6222000011112222'),
                     page.format('622200******2222'))
        self.assertEqual(found['number'], '6222000011112222')
        self.assertEqual([n['page'] for n in found['notes']], [2])
        self.assertIn('账号为“6222000011112228”', found['notes'][0]['message'])

    def test_monthly_periods_are_joined(self):
        found = read(*('起止日期：2024{0}01-2024{0}28'.format(month) + ROW for month in ('01', '02', '03')))
        self.assertEqual((found['start'], found['end'], found['notes']), ('2024-01-01', '2024-03-28', []))

    def test_ledger_reports_transactions_outside_period(self):
        merged = ledger.merge([dict(page_no=1, status='done', text='起止日期：20240201-20240229' + ROW)])
        self.assertIn('有 1 笔交易的日期不在起止日期', merged['account']['notes'][0]['message'])


if __name__ == '__main__':
    unittest.main()
