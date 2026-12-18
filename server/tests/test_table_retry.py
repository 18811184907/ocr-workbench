"""契约修订 29：增强图重识别与择优。只使用虚构报表和本地替身。"""
import base64
import io
import json
import unittest
from unittest.mock import patch

import test_model_concurrency
from test_layout import layout_reply
from server import checks, pdf_render
from server.config import load_config
from server.model_profiles import ModelProfiles
from server.runtime_settings import RuntimeSettings

ORDER = [kind for kind, _ in pdf_render.ENHANCEMENTS]


def sheet(total='100.00', extra=()):
    """虚构资产负债表；total 改动后「资产总计」勾稽不符。"""
    lines = ['流动资产合计 60.00 50.00', '非流动资产合计 40.00 40.00', '资产总计 %s 90.00' % total,
             '流动负债合计 30.00 20.00', '非流动负债合计 10.00 10.00', '负债合计 40.00 30.00',
             '所有者权益合计 60.00 60.00', '负债和所有者权益合计 100.00 90.00'] + list(extra)
    return '资产负债表\n' + '\n'.join(lines)


def reply(text):
    title, body = text.split('\n', 1) if '\n' in text else (text, '')
    blocks = [dict(block_label='doc_title', block_bbox=[0, 0, 900, 50], block_content=title)]
    if body:
        blocks.append(dict(block_label='text', block_bbox=[0, 60, 900, 900], block_content=body))
    return layout_reply(blocks)


def table(content):
    return layout_reply([dict(block_label='table', block_bbox=[0, 0, 900, 900], block_content=content)])


class Score(unittest.TestCase):
    def test_complete_sheet(self):
        self.assertEqual(checks.financial_score(sheet()),
                         dict(expected=7, keys=7, executed=8, passed=8, failed=0))

    def test_failed_and_unexecutable_rules(self):
        self.assertEqual(checks.financial_score(sheet('99.00'))['failed'], 2)
        # 只有标题、没有金额：勾稽无法执行，不算通过。
        self.assertEqual(checks.financial_score('资产负债表\n流动资产合计'),
                         dict(expected=7, keys=0, executed=0, passed=0, failed=0))

    def test_total_name_variants(self):
        for name in ('负债和所有者权益合计', '负债及所有者权益总计', '负债和股东权益合计'):
            items = dict(checks.financial_items(name + ' 100.00 90.00'))
            self.assertIn('负债和所有者权益总计', items, name)


class Enhance(unittest.TestCase):
    def setUp(self):
        if not pdf_render.available():
            self.skipTest('缺少 Pillow / pypdfium2')
        image = pdf_render.image_module().new('RGB', (200, 300), (200, 200, 200))
        buffer = io.BytesIO()
        image.save(buffer, 'PNG')
        self.raw = buffer.getvalue()

    def test_variants_are_jpeg_copies(self):
        before = bytes(self.raw)
        sizes = {}
        for kind in ORDER:
            data = pdf_render.enhance(self.raw, kind)
            self.assertTrue(data.startswith(b'\xff\xd8'), kind)
            with pdf_render.image_module().open(io.BytesIO(data)) as image:
                sizes[kind] = image.size
        self.assertEqual(self.raw, before)
        self.assertEqual(sizes, dict(jpeg75=(200, 300), contrast=(200, 300), upscale=(300, 450)))

    def test_upscale_cap_and_bad_input(self):
        large = pdf_render.image_module().new('RGB', (100, 4000))
        buffer = io.BytesIO()
        large.save(buffer, 'PNG')
        self.assertIsNone(pdf_render.enhance(buffer.getvalue(), 'upscale'))
        self.assertIsNone(pdf_render.enhance(b'not an image', 'jpeg75'))
        self.assertIsNone(pdf_render.enhance(self.raw, 'unknown'))


class Worker(unittest.TestCase):
    def setUp(self):
        test_model_concurrency.ModelConcurrencyTests.setUp(self)
        self.settings = self.worker.config = RuntimeSettings(self.db, load_config(environ={}))
        models = ModelProfiles(self.settings)

        def model(protocol):
            return models.save(dict(name=protocol, protocol=protocol, base_url='http://localhost',
                                    model=protocol))['model']['id']
        self.layout = model('paddlex_layout')
        self.backup = self.settings.base.loop_fallback_model_id = model('openai')

    def run_page(self, replies, code='financial_statement'):
        strategy = dict(code=code, model_id=0, layout=True, layout_model_id=self.layout)
        self.db.execute('UPDATE documents SET strategy=? WHERE id=1', (json.dumps(strategy),))
        self.db.execute("UPDATE pages SET status='queued',model_text=NULL,text=NULL WHERE id=1")
        page = self.db.one('SELECT * FROM pages WHERE id=1')
        stored = self.worker.storage.read(page['image_path'])
        replies, self.sent = iter(replies), []

        def respond(request, *args, **kwargs):
            body = json.loads(request.data.decode())
            self.sent.append(base64.b64decode(body['file']) if 'file' in body else 'chat')
            if 'messages' in body:
                self.chat = json.dumps(body['messages'], ensure_ascii=False)
            value = next(replies)
            if isinstance(value, Exception):
                raise value
            return io.BytesIO(json.dumps(value).encode())
        with patch('server.ocr_client.build_opener') as opener, \
                patch('server.queue_worker.pdf_render.enhance', side_effect=lambda raw, kind: kind.encode()):
            opener.return_value.open.side_effect = respond
            self.worker.process(1)
        self.assertEqual(self.worker.storage.read(page['image_path']), stored)  # 原件不动
        self.assertFalse(self.worker.model_slots.used)
        row = self.db.one('SELECT * FROM pages WHERE id=1')
        audit = self.db.one("SELECT detail_json FROM audit_log WHERE action='recognize_done' "
                            'ORDER BY id DESC LIMIT 1')
        return row, json.loads(audit['detail_json']).get('table_retry')

    def test_sparse_table_stops_at_first_complete(self):
        row, trail = self.run_page([table('甲 1'), table('甲 1'), table('丁 4\n戊 5\n己 6')], code='other')
        self.assertEqual(self.sent[1:], [b'jpeg75', b'contrast'])
        self.assertEqual((row['finish_reason'], row['status']), ('stop', 'done'))
        self.assertEqual((trail['trigger'], trail['tries'], trail['chosen']), ('table_sparse', 2, 'contrast'))
        self.assertEqual(trail['reason'], '表格完整，提前结束')
        self.assertIn('已改用增强图：对比度增强', row['model_label'])

    def test_all_sparse_keeps_flag_and_skips_loop_fallback(self):
        row, trail = self.run_page([table('甲 1')] * 4, code='other')
        self.assertEqual(len(self.sent), 4)
        self.assertNotIn('chat', self.sent)
        self.assertEqual((row['finish_reason'], trail['chosen']), ('table_sparse', 'original'))

    def test_financial_candidates_ranked_by_checks(self):
        row, trail = self.run_page([table('甲 1'), reply('资产负债表\n流动资产合计'), reply(sheet('99.00')), reply(sheet())])
        self.assertEqual(trail['trigger'], 'table_sparse')
        self.assertEqual(trail['attempts'][1]['executed'], 0)  # 无法执行，不当作通过，继续重试
        self.assertEqual(trail['chosen'], 'upscale')
        self.assertIn('勾稽 8/8 项相符', trail['reason'])
        self.assertIn('资产总计 100.00', row['model_text'])

    def test_unexecutable_candidate_loses_to_checked_one(self):
        row, trail = self.run_page([table('甲 1'), reply('资产负债表\n流动资产合计'), reply(sheet('99.00')),
                                    reply('资产负债表\n流动资产合计')])
        self.assertEqual((trail['tries'], trail['chosen']), (3, 'contrast'))
        self.assertEqual(trail['reason'], '均未完全通过，按结构、关键字段与勾稽结果择优')

    def test_check_failure_alone_does_not_retry_whole_page(self):
        row, trail = self.run_page([reply(sheet('99.00'))])
        self.assertEqual((len(self.sent), trail), (1, None))

    def test_no_retry_when_verified_or_disabled(self):
        row, trail = self.run_page([reply(sheet())])
        self.assertEqual((len(self.sent), trail), (1, None))
        self.settings.base.table_retry_limit = 0
        row, trail = self.run_page([table('甲 1')], code='other')
        self.assertEqual((len(self.sent), trail, row['finish_reason']), (1, None, 'table_sparse'))

    def test_limit_and_service_error(self):
        self.settings.base.table_retry_limit = 1
        row, trail = self.run_page([table('甲 1'), table('甲 1')], code='other')
        self.assertEqual(self.sent[1:], [b'jpeg75'])
        self.settings.base.table_retry_limit = 3
        self.settings.base.layout_fallback = True
        row, trail = self.run_page([table('甲 1'), layout_reply(error=1)], code='other')
        self.assertEqual(len(self.sent), 2)  # 出错即停，也不转常规识别
        self.assertEqual((row['finish_reason'], trail['chosen']), ('table_sparse', 'original'))
        self.assertIn('error', trail['attempts'][1])

    def test_loop_fallback_still_used_without_enhancement(self):
        normal = dict(choices=[dict(message=dict(content='备用'), finish_reason='stop')])
        row, trail = self.run_page([table('9' * 500), normal], code='bank_statement')
        self.assertEqual((row['finish_reason'], row['model_text'], trail), ('loop_fallback', '备用', None))
        # 备用模型用类别建议提示词，流水按表格输出（类别未填提示词时）。
        self.assertIn('表格用 Markdown 表格保留行列', self.chat)


if __name__ == '__main__':
    unittest.main()
