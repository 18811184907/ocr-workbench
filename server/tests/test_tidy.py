import re
import unittest

from server.tidy import tidy


TABLE = '| 项目 | 金额 |\n| --- | --- |\n| 车费 | 10 |'
RECEIPT = (
    '| 序号 | 日期       | 事由           | 类别   | 金额（元） |\n'
    '| ---- | ---------- | -------------- | ------ | --------- |\n'
    '| 5    | 2026-11-05 | 北京至长沙高铁 | 交通费 | 649.00   |\n\n'
    '合计 |  |  |  | 2390.30 |\n\n'
    '大写金额：贰仟叁佰玖拾元叁角整  \n'
)


class TidyTests(unittest.TestCase):
    def test_removes_whole_document_fence(self):
        for language in ('markdown', 'md', 'text', ''):
            with self.subTest(language=language):
                self.assertEqual(tidy(' \n```' + language + '\n正文\n```\n'), '正文')

    def test_preserves_internal_unsupported_and_unclosed_fences(self):
        for text in ('前文\n```md\n正文\n```\n后文', '```python\nprint(1)\n```',
                     '```md\n正文', '```md\n甲\n```\n乙\n```'):
            with self.subTest(text=text):
                self.assertEqual(tidy(text), text)

    def test_removes_only_short_first_nonempty_introduction(self):
        for intro in ('以下是识别结果：', '识别结果如下：', '以下是图片中的文字：', '图中文字如下:'):
            with self.subTest(intro=intro):
                self.assertEqual(tidy('\n' + intro + '\n正文'), '正文')
        self.assertEqual(tidy('```md\n以下是识别结果：\n正文\n```'), '正文')

    def test_preserves_other_intro_like_content(self):
        for text in ('以下是识别结果。\n正文', '说明：\n正文',
                     '以下是' + '文字' * 14 + '：\n正文',
                     '正文\n识别结果如下：', '识别结果如下：正文',
                     '具体要求如下：\n正文', '现将有关事项通知如下：\n正文', '如下:\n正文'):
            with self.subTest(text=text):
                self.assertEqual(tidy(text), text)

    def test_repairs_matching_table_rows_with_zero_or_one_blank(self):
        for gap in ('\n', '\n\n'):
            for row in ('合计 | 10', '合计 | 10 |', '| 合计 | 10', '| 合计 | 10 |'):
                with self.subTest(gap=gap, row=row):
                    result = tidy(TABLE + gap + row)
                    self.assertEqual(result, TABLE + '\n| 合计 | 10 |')
        self.assertEqual(tidy(TABLE + '\n\n合计 | 10\n\n税额 | 1'),
                         TABLE + '\n| 合计 | 10 |\n| 税额 | 1 |')

    def test_preserves_non_table_and_nonmatching_rows(self):
        for text in ('普通含 | 的句子', TABLE + '\n\n合计 | 10 | 多列',
                     TABLE + '\n说明\n合计 | 10',
                     '| 项目 | 金额 |\n\n合计 | 10',
                     '前文\n```md\n' + TABLE + '\n\n合计 | 10\n```'):
            with self.subTest(text=text):
                self.assertEqual(tidy(text), text)
        self.assertEqual(tidy(TABLE + '\n\n\n合计 | 10'), TABLE + '\n\n合计 | 10')

    def test_receipt_from_demo(self):
        expected = RECEIPT.replace('\n\n合计', '\n| 合计').rstrip()
        self.assertEqual(tidy(RECEIPT), expected)

    def test_trims_trailing_whitespace_and_excess_newlines(self):
        self.assertEqual(tidy(' \n甲  \n\t\n\n\n乙\t \n '), '甲\n\n乙')
        self.assertEqual(tidy('甲\n\n乙\n  丙'), '甲\n\n乙\n  丙')
        self.assertEqual(tidy('繁體，标点。\n甲\n乙'), '繁體，标点。\n甲\n乙')
        for text in ('', '  \t\n\r\n'):
            self.assertEqual(tidy(text), '')

    def test_content_preservation_for_corpus(self):
        # Only an explicitly identified introductory line may remove content.
        corpus = [(RECEIPT, ''), (TABLE + '\n\n合计 | 10', ''),
                  ('正文\n```md\n中间代码\n```', ''),
                  ('```markdown\n繁體，标点。\n```', 'markdown'),
                  ('```text\n以下是识别结果：\n甲乙\n```', 'text以下是识别结果：'),
                  ('以下是图片中的文字：\n甲\n\n乙', '以下是图片中的文字：'),
                  ('普通含 | 的句子\n一-二 `三`', ''), ('', '')]
        def content(text):
            return re.sub(r'[\s`|\-]', '', text)
        for source, removed in corpus:
            with self.subTest(source=source):
                result = content(tidy(source))
                iterator = iter(content(source))
                self.assertTrue(all(any(char == candidate for candidate in iterator) for char in result))
                # Fence language labels are part of the allowed wrapper markers.
                self.assertEqual(result, content(source).replace(content(removed), '', 1)
                                 if removed else content(source))


class CodeMarkTest(unittest.TestCase):
    def test_qr_glyph_runs_become_one_mark(self):
        self.assertEqual(tidy('登记机关\n\n' + '█' * 8 + '\n\n（印章）北京'),
                         '登记机关\n\n（二维码）\n\n（印章）北京')
        grid = '■' * 7 + '\n' + '■ ' * 6 + '\n█' + '▀' * 5 + '█\n下文'
        self.assertEqual(tidy(grid), '（二维码）\n下文')
        self.assertEqual(tidy('扫码查询 ' + '█' * 8), '扫码查询 （二维码）')

    def test_thresholds(self):
        for text in ('☐', '■□☐' * 8, '█' * 7, '□' * 6 + '\n' + '■' * 6):
            self.assertEqual(tidy(text), text)
        self.assertEqual(tidy('（二维码）' + '▀' * 8), '（二维码）')

    def test_checkboxes_and_short_runs_stay(self):
        text = '是否同意：☐ 是 ☐ 否\n☐☐☐ 三个不动'
        self.assertEqual(tidy(text), text)
