"""契约修订 31：输出过长或循环时分条带重识别。只使用合成图像与本地替身，不依赖任何真实材料。"""
import base64
import io
import json
import threading
import unittest
from unittest.mock import patch

import test_model_concurrency
from server import bands, pdf_render
from server.documents import page_warnings


def profile(height, ink_rows, width=100, value=30):
    """合成墨迹表：ink_rows 中的行有墨迹，其余为空白。"""
    rows = [0] * height
    for y in ink_rows:
        rows[y] = value
    return rows


class CutPoints(unittest.TestCase):
    def test_prefers_blank_band_nearest_target(self):
        rows = profile(300, [y for y in range(300) if not 130 <= y < 145 and not 148 <= y < 153])
        (point, clean), = bands.cut_points(rows, 100, 0, 300, 2)
        self.assertTrue(clean)
        self.assertTrue(148 <= point < 153)  # 离目标 150 最近的空白带，哪怕它更短

    def test_dense_table_ignores_far_blank_band(self):
        # 表格内没有空白行，只有表格下方远离目标的一段空白：不跑到那里切，改在目标附近墨迹最少处切。
        rows = profile(600, [y for y in range(600) if not 470 <= y < 520])
        rows[300] = 1
        (point, clean), = bands.cut_points(rows, 100, 0, 600, 2)
        self.assertEqual((point, clean), (300, False))

    def test_dense_page_overlaps(self):
        rows = profile(300, range(300))
        rows[160] = 1  # 墨迹最少的一行，但仍高于空白阈值
        self.assertEqual(bands.cut_points(rows, 100, 0, 300, 2), [(160, False)])
        pad = int(300 * bands.OVERLAP)
        self.assertEqual(bands.plan(rows, 100, 0, 300, 2, 300), [(0, 160 + pad), (160 - pad, 300)])

    def test_blank_cut_has_no_overlap_and_segments_keep_minimum(self):
        rows = profile(300, [y for y in range(300) if y % 50 >= 5])
        plan = bands.plan(rows, 100, 0, 300, 3, 300)
        self.assertEqual(len(plan), 3)
        self.assertEqual([a for a, _ in plan[1:]], [b for _, b in plan[:-1]])
        self.assertTrue(all(b - a >= 60 for a, b in plan))

    def test_region_too_small_is_not_split(self):
        self.assertEqual(bands.plan([0], 100, 0, 1, 2, 1), [(0, 1)])
        self.assertEqual(bands.cut_points([0] * 2, 100, 0, 2, 3), [])

    def test_parts_by_reason(self):
        self.assertEqual(bands.parts_for('near_limit'), 2)
        self.assertEqual([bands.parts_for(r) for r in ('length', 'repetition', 'length_repetition')], [3, 3, 3])


class Assess(unittest.TestCase):
    TABLE = '| 项目 | 金额 |\n| --- | --- |\n| 货币资金 | 1.00 |'

    def test_blank_row_loop_is_removed_and_reported(self):
        text = self.TABLE + '\n' + '\n'.join(['|  |  |'] * 12)
        cleaned, looped = bands.blank_loop(text)
        self.assertTrue(looped)
        self.assertEqual(cleaned, self.TABLE)
        self.assertEqual(bands.assess(text, 'stop', {}, 1000)[1:], (False, 'blank_loop'))

    def test_few_blank_rows_are_kept(self):
        text = self.TABLE + '\n|  |  |\n|  |  |'
        self.assertEqual(bands.blank_loop(text), (text, False))

    def test_sparse_output_fails(self):
        self.assertEqual(bands.assess('城市供', 'stop', {}, 1000, expected=12)[1:], (False, 'sparse'))
        self.assertTrue(bands.assess(self.TABLE, 'stop', {}, 1000, expected=3)[1])  # 估计行数太少不判断

    def test_text_lines_ignore_rules(self):
        rows = [0] * 100
        for y in list(range(10, 20)) + list(range(30, 38)):
            rows[y] = 40  # 两行文字
        rows[25] = rows[26] = 100  # 横线
        for y in range(40, 90):
            rows[y] = 2  # 只有竖线
        self.assertEqual(bands.text_lines(rows, 100, 0, 100), 2)

    def test_reasons(self):
        self.assertEqual(bands.assess(self.TABLE, 'stop', {'completion_tokens': 10}, 1000)[1:], (True, 'ok'))
        self.assertEqual(bands.assess(self.TABLE, 'length', {}, 1000)[2], 'length')
        self.assertEqual(bands.assess(self.TABLE, 'stop', {'completion_tokens': 900}, 1000)[2], 'near_limit')
        loop = '\n'.join(['同一行文字 1.00'] * 30)
        self.assertEqual(bands.assess(loop, 'stop', {}, 1000)[2], 'repetition')


class BandConfig(unittest.TestCase):
    def test_rule_appended_to_copy(self):
        from types import SimpleNamespace
        config = SimpleNamespace(prompt='识别图中文字', model='Qwen3-VL-32B')
        copied = bands.band_config(config)
        self.assertTrue(copied.prompt.endswith(bands.RULE))
        self.assertEqual(config.prompt, '识别图中文字')

    def test_task_prompt_models_untouched(self):
        from types import SimpleNamespace
        for config in (SimpleNamespace(prompt='OCR:', model='x'), SimpleNamespace(prompt='', model='x'),
                       SimpleNamespace(prompt='识别', model='PaddleOCR-VL')):
            self.assertIs(bands.band_config(config), config)


class Join(unittest.TestCase):
    def test_overlap_rows_removed_at_seam(self):
        first = '| 项目 | 金额 |\n| --- | --- |\n| 甲 | 1.00 |\n| 乙 | 2.00 |'
        second = '| 乙 | 2.00 |\n| --- | --- |\n| 丙 | 3.00 |'
        joined = bands.join([first, second])
        self.assertEqual(joined.count('| 乙 | 2.00 |'), 1)
        self.assertIn('| 丙 | 3.00 |', joined)

    def test_rows_without_numbers_are_not_deduplicated_alone(self):
        first = '甲\n小计'
        second = '小计\n乙'
        self.assertEqual(bands.join([first, second]).count('小计'), 2)

    def test_empty_column_dropped_so_strips_continue(self):
        first = '| 项目 |  | 行次 | 金额 |\n| --- | --- | --- | --- |\n| 甲 |  | 1 | 1.00 |'
        second = '| 乙 | 2 | 2.00 |\n| --- | --- | --- |\n| 丙 | 3 | 3.00 |'
        lines = bands.join([first, second]).splitlines()
        self.assertEqual(sum(1 for line in lines if set(line.replace('|', '').split()) <= {'---'}), 1)
        self.assertIn('| 丙 | 3 | 3.00 |', lines)

    def test_column_with_content_kept(self):
        text = '| a | b |\n| --- | --- |\n| 1 |  |\n|  | 2 |'
        self.assertEqual(bands.drop_empty_columns(text), text)

    def test_empty_strips_skipped(self):
        self.assertEqual(bands.join(['', '甲 1.00', '  ']), '甲 1.00')

    def test_content_lines(self):
        self.assertEqual(bands.content_lines('| 甲 | 1 |\n|  |  |\n\n| --- | --- |'), 1)


class Run(unittest.TestCase):
    def setUp(self):
        self.rows = profile(600, [y for y in range(600) if y % 100 >= 10])
        patcher = patch('server.bands.pdf_render.strip_jpeg', side_effect=lambda raw, top, bottom, scale: (top, bottom))
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_bands(self, behave, depth=2, finish='length', max_calls=bands.MAX_CALLS):
        seen = []

        def call(image):
            seen.append(image)
            return behave(*image)
        result = bands.run(b'raw', (100, 600, self.rows), finish, depth, call,
                           lambda fn, items: [fn(item) for item in items], 1000, max_calls)
        return result, seen

    def test_all_bands_ok(self):
        result, seen = self.run_bands(lambda top, bottom: ('行 %d 1.00' % top, 'stop', {}))
        self.assertTrue(result['complete'])
        self.assertEqual(len(seen), 3)
        self.assertEqual(seen[0][0], 0)
        self.assertEqual(seen[-1][1], 600)
        self.assertEqual([x for x in result['text'].splitlines() if x], ['行 %d 1.00' % top for top, _ in seen])

    def test_failed_band_is_halved_then_recovers(self):
        def behave(top, bottom):
            return ('', 'length', {}) if top == 0 and bottom - top > 150 else ('行 %d 1.00' % top, 'stop', {})
        result, seen = self.run_bands(behave)
        self.assertTrue(result['complete'])
        self.assertEqual(result['calls'], 5)
        self.assertEqual([s['depth'] for s in result['segments']], [1, 1, 0, 0])
        tops = [int(line.split()[1]) for line in result['text'].splitlines() if line]
        self.assertEqual(tops, sorted(tops))  # 再切的条带按原位置拼接

    def test_depth_limit_leaves_incomplete(self):
        result, seen = self.run_bands(lambda top, bottom: ('', 'length', {}) if top == 0 else
                                      ('行 %d 1.00' % top, 'stop', {}), depth=1)
        self.assertFalse(result['complete'])
        self.assertEqual(result['segments'][0]['reason'], 'length')
        self.assertEqual(result['segments'][0]['depth'], 1)

    def test_call_budget(self):
        result, seen = self.run_bands(lambda top, bottom: ('', 'length', {}), max_calls=4)
        self.assertEqual(len(seen), 4)
        self.assertFalse(result['complete'])
        self.assertIn('skipped', [s['reason'] for s in result['segments']])

    def test_service_error_is_not_retried(self):
        from server.ocr_client import ServiceError

        def behave(top, bottom):
            if top == 0:
                raise ServiceError('UPSTREAM', 'x', 502)
            return '行 1.00', 'stop', {}
        result, seen = self.run_bands(behave)
        self.assertEqual(len(seen), 3)
        self.assertEqual(result['segments'][0]['reason'], 'error')
        self.assertEqual(result['attempts'][0]['code'], 'UPSTREAM')


class Render(unittest.TestCase):
    def setUp(self):
        if not pdf_render.available():
            self.skipTest('缺少 Pillow / pypdfium2')

    def test_ink_rows_and_strip(self):
        Image = pdf_render.image_module()
        image = Image.new('RGB', (50, 100), (255, 255, 255))
        for y in range(20, 30):
            for x in range(10, 40):
                image.putpixel((x, y), (0, 0, 0))
        buffer = io.BytesIO()
        image.save(buffer, 'PNG')
        width, height, rows = pdf_render.ink_rows(buffer.getvalue())
        self.assertEqual((width, height), (50, 100))
        self.assertEqual(rows[25], 30)
        self.assertEqual(rows[50], 0)
        strip = pdf_render.strip_jpeg(buffer.getvalue(), 10, 50, 1.5)
        with Image.open(io.BytesIO(strip)) as part:
            self.assertEqual(part.size, (75, 60))
        self.assertIsNone(pdf_render.ink_rows(b'not an image'))
        self.assertIsNone(pdf_render.strip_jpeg(buffer.getvalue(), 10, 12))


class Warnings(unittest.TestCase):
    def test_band_warnings(self):
        self.assertEqual([w['code'] for w in page_warnings('band_split')], ['band_split'])
        self.assertEqual([w['code'] for w in page_warnings('band_partial')], ['band_partial'])


class Worker(unittest.TestCase):
    """整页撞上限后自动分条带；条带并行只用空闲名额。"""

    def setUp(self):
        if not pdf_render.available():
            self.skipTest('缺少 Pillow / pypdfium2')
        test_model_concurrency.ModelConcurrencyTests.setUp(self)
        Image = pdf_render.image_module()
        image = Image.new('RGB', (200, 600), (255, 255, 255))
        for y in range(600):
            if y % 100 >= 10:
                for x in range(20, 180, 3):
                    image.putpixel((x, y), (0, 0, 0))
        buffer = io.BytesIO()
        image.save(buffer, 'PNG')
        self.worker.storage.read.return_value = buffer.getvalue()
        self.lock = threading.Lock()

    def run_page(self, band_reply, whole=('| 甲 | 1.00 |', 'length', {})):
        self.calls = []

        def recognize(data, size, config, mock):
            with self.lock:
                self.calls.append(data.get('request_id'))
                first = len(self.calls) == 1
            if first:
                return whole
            encoded = data['image'].split(';base64,', 1)[1]
            with pdf_render.image_module().open(io.BytesIO(base64.b64decode(encoded))) as image:
                return band_reply(image.size[1])
        with patch('server.queue_worker.recognize', side_effect=recognize):
            self.worker.process(1)
        self.assertEqual(self.worker.slots.used, 0)
        self.assertEqual(self.worker.model_slots.used, {})
        row = self.db.one('SELECT * FROM pages WHERE id=1')
        detail = self.db.one("SELECT detail_json FROM audit_log WHERE action='recognize_done'")
        return row, json.loads(detail['detail_json']) if detail else None

    def test_bands_replace_truncated_page(self):
        row, detail = self.run_page(lambda height: ('| 行 | %d.00 |' % height, 'stop', {}))
        self.assertEqual((row['status'], row['finish_reason']), ('done', 'band_split'))
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(detail['band_retry']['chosen'], 'bands')
        self.assertTrue(detail['band_retry']['complete'])

    def test_incomplete_bands_kept_only_when_richer(self):
        row, detail = self.run_page(lambda height: ('', 'length', {}) if height > 200 else
                                    ('| 行 | 1.00 |\n| 行二 | 2.00 |', 'stop', {}))
        self.assertEqual((row['status'], row['finish_reason']), ('truncated', 'band_partial'))
        self.assertFalse(detail['band_retry']['complete'])

    def test_poor_bands_keep_original(self):
        row, detail = self.run_page(lambda height: ('', 'length', {}))
        self.assertEqual((row['status'], row['finish_reason']), ('truncated', 'length'))
        self.assertEqual(row['text'], '| 甲 | 1.00 |')
        self.assertEqual(detail['band_retry']['chosen'], 'original')

    def test_disabled(self):
        self.config.band_retry_depth = 0
        row, detail = self.run_page(lambda height: ('x', 'stop', {}))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(row['finish_reason'], 'length')
        self.assertNotIn('band_retry', detail)

    def test_finished_page_not_banded(self):
        row, _ = self.run_page(lambda height: ('x', 'stop', {}), whole=('| 甲 | 1.00 |', 'stop', {}))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(row['status'], 'done')


if __name__ == '__main__':
    unittest.main()
