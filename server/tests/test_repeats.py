"""契约修订 25：模型重复循环的压缩。"""
import unittest

from server.repeats import collapse_repeats


class RepeatsTest(unittest.TestCase):
    def test_line_loops_collapse_to_one_group(self):
        text = '尺寸表\n\n' + '前沿直段 3073\n\n' * 40 + '前沿直段 307'
        out, hit = collapse_repeats(text)
        self.assertTrue(hit)
        self.assertEqual(out.count('前沿直段 3073'), 1)
        self.assertTrue(out.startswith('尺寸表'))
        group = '机构名称：甲\n发证机关：乙\n类型：金融\n机构名称：丙\n持有人：丁\n类型：服务\n'
        out, hit = collapse_repeats('开头\n' + group * 9)
        self.assertTrue(hit)
        self.assertEqual(out.count('持有人：丁'), 1)
        # 修订 26：15 行一组的循环（真实材料「机构投诉」段）同样压缩。
        block = '机构投诉4\n' + ''.join('第{}行：受理部门与处理时限\n'.format(i) for i in range(14))
        out, hit = collapse_repeats('机构投诉3\n正文\n' + block * 30)
        self.assertTrue(hit)
        self.assertEqual(out.count('机构投诉4'), 1)

    def test_inline_loops_collapse(self):
        out, hit = collapse_repeats('高工工下及相线' + '印' * 300)
        self.assertEqual((out, hit), ('高工工下及相线印', True))
        out, hit = collapse_repeats('甲乙' * 12)
        self.assertEqual((out, hit), ('甲乙', True))

    def test_legitimate_content_untouched(self):
        for text in ('附件：1. ________________\n2. ................\n———————————————',
                     '账号 0000000000000000\n金额 1000000000.00',
                     '\n'.join(['| | | |'] * 8),
                     '第一条\n第二条\n第三条\n第四条\n第五条',
                     '重复\n重复\n重复\n重复',  # 少于 5 次
                     ''):
            self.assertEqual(collapse_repeats(text), (text, False), text)


if __name__ == '__main__':
    unittest.main()
