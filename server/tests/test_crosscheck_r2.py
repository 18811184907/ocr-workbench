"""修订 28。只使用虚构报表和本地替身。"""
import json
import unittest

import test_model_concurrency
from dbfixture import sqlite_only
from test_crosscheck import page
from test_layout import layout_reply
from server import checks, layout_client
from server.config import load_config
from server.documents import Documents
from server.runtime_settings import RuntimeSettings


class Rules(unittest.TestCase):
    def test_dates(self):
        bad = '32101 101010 0.00 1.00\n' * 15 + '20250230 0.00 1.00\n20251301 0.00 1.00'
        for n, group in enumerate(checks.evaluate([page(bad), page(bad, 2)], True), 1):
            self.assertEqual(len(group), 2)
            self.assertEqual(group[0]['message'], f'第 {n} 页：15 行日期不完整，可能被扫描边缘截去或漏识别（如 32101 101010）')
            self.assertEqual(group[0]['detail'], ['32101 101010'] * 15)
            self.assertEqual(group[1]['message'], f'第 {n} 页：2 行日期不合法（如 20250230）')
            self.assertEqual(group[1]['detail'], ['20250230', '20251301'])

    def test_sparse(self):
        for height, content, expected in [
                (300, '甲 1\n乙 2', True), (299, '甲 1', False), (300, '甲 1\n乙 2\n丙 3', False),
                (20, '甲 1\n乙 2\n丙 3 <nl>', True), (300, '', True),
                (300, '<table><tr><td colspan="2">甲</td></tr><tr><td>1</td></tr>'
                      '<tr><td>2</td></tr><tr><td>3</td></tr></table>', False)]:
            flags = []
            block = dict(block_label='table', block_bbox=[0, 0, 1000, height], block_content=content)
            layout_client.to_grounded(layout_reply([block])['result'], flags)
            self.assertEqual('table_sparse' in flags, expected, content)

    def financial(self, *texts):
        return checks.evaluate([page(t, i) for i, t in enumerate(texts, 4)], False, financial=True)

    def test_equations(self):
        cases = [('流动资产合计', '非流动资产合计', '资产总计', 12),
                 ('流动负债合计', '非流动负债合计', '负债合计', 12),
                 ('负债合计', '所有者权益合计', '负债和所有者权益总计', 12),
                 ('利润总额', '所得税费用', '净利润', 8),
                 ('营业利润', '营业外收入', '营业外支出', '利润总额', 11)]
        for kind in ('经营', '投资', '筹资'):
            cases.append((kind+'活动现金流入小计', kind+'活动现金流出小计', kind+'活动产生的现金流量净额', 8))
        for *names, result in cases:
            with self.subTest(names=names):
                data = ''.join(f'{k} {v}.00 {v}.00\n' for k, v in zip(names[:-1], [10, 2, 1]))
                self.assertEqual(self.financial(data), [[]])
                for a, b, labels in [('00','00',[]), ('01','00',['期末']), ('00','01',['期初']), ('01','01',['期末','期初'])]:
                    group, = self.financial(data + f'{names[-1]} {result}.{a} {result}.{b}')
                    self.assertEqual([w['code'] for w in group], ['check_financial'] * len(labels))
                    for label, w in zip(labels, group):
                        self.assertIn(label, w['message'])
                        self.assertIn(names[-1], w['message'])

    def test_two_sides_html_and_cross_page(self):
        left = '|△ 资产 总计：|12|1,234.50|—|▲其中：负债合计|103|1,234.50|-|'
        right = '<table><tr><td>*股东权益合计</td><td>1</td><td>-</td><td>—</td></tr>' \
                '<tr><td>负债和股东权益总计</td><td>2</td><td>1,234.50</td><td>0.00</td></tr></table>'
        self.assertEqual(self.financial(left, '', right), [[], [], []])
        for source, label in [(right.replace('234.50','234.51'), '期末'), (right.replace('0.00','0.01'), '期初')]:
            groups = self.financial(left, '', source)
            self.assertEqual(list(map(len, groups)), [0, 0, 2])
            for w in groups[-1]:
                for token in ('第 4 页', '第 6 页', label, '≠'):
                    self.assertIn(token, w['message'])
        self.assertEqual(self.financial('|资产总计||2.00|负债和所有者权益总计|1.00|2.00|'), [[]])

    def test_missing(self):
        for title in ('资产负债表', '利润表', '现金流量表'):
            text = '# '+title+'\n甲 1.00\n乙 2.00\n丙 3.00\n丁 4.00'
            self.assertEqual(self.financial(text), [[dict(code='check_missing', message='第 4 页：报表数据疑似缺失')]])
            self.assertEqual(self.financial(text+'\n戊 -'), [[]])
        self.assertEqual(self.financial('请参照利润表附注'), [[]])

    def test_spaced_names_and_blank_row_number(self):
        for text in ('资产 总计 100.00\n负债和股东权益总计 100.01',
                     '|资产总计||100.00|200.00|负债和股东权益总计|20|100.01|200.00|'):
            group, = self.financial(text)
            self.assertEqual(len(group), 1)
            self.assertIn('期末 100.00', group[0]['message'])


class Integration(unittest.TestCase):
    def setUp(self):
        test_model_concurrency.ModelConcurrencyTests.setUp(self)
        self.settings = self.worker.config = RuntimeSettings(self.db, load_config(environ={}))

    @sqlite_only
    def test_script(self):
        from qa.crosscheck.run import inspect
        config = self.settings.base
        config.data_dir = str(self.db.path.parent)
        self.db.execute("UPDATE pages SET status='done',text='利润表' WHERE id=1")
        for code, expected in [('financial_statement', ['check_missing']), ('bank_statement', [])]:
            self.db.execute('UPDATE documents SET strategy=? WHERE id=1', (json.dumps(dict(code=code)),))
            before = self.db.path.read_bytes()
            self.assertEqual([w['code'] for w in inspect(config, 1)[0]['warnings']], expected)
            self.assertEqual(self.db.path.read_bytes(), before)

    def test_switch_and_page(self):
        self.db.execute('UPDATE documents SET strategy=? WHERE id=1', (json.dumps(dict(code='financial_statement')),))
        self.db.execute("UPDATE pages SET status='done',text='资产总计 100.00' WHERE id=1")
        row = self.db.one('SELECT * FROM pages WHERE id=2')
        row.update(status='done', page_no=4, text='资产负债表\n负债和所有者权益总计 200.00')
        docs = Documents(self.db, self.worker)
        self.assertCountEqual([w['code'] for w in docs.page_detail(row)['warnings']], ['check_financial','check_missing'])
        self.settings.base.financial_check = False
        self.assertEqual(docs.page_detail(row)['warnings'], [])
