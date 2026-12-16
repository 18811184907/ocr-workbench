import base64
import io
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from server import layout_client, pdf_render, qr_detect
from server.config import DEFAULTS
from server.grounding import render
from server.queue_worker import QueueWorker
from server.tests import test_qr_detect


class LayoutQR(unittest.TestCase):
    def convert(self, blocks, boxes, angle=0):
        rows = [dict(block_label=k, block_content=t, block_bbox=b) for k, t, b in blocks]
        page = dict(width=100, height=100, parsing_res_list=rows, doc_preprocessor_res=dict(angle=angle))
        return render(layout_client.to_grounded(dict(layoutParsingResults=[dict(prunedResult=page)]),
                                                qr_boxes=boxes))

    def test_image_and_symbol(self):
        for label, content in [('image', '杂字'), ('header_image', ''), ('chart', '图'), ('text', '☐。')]:
            text, regions = self.convert([(label, content, [0, 0, 25, 25])], [[0, 0, .2, .2]])
            self.assertEqual(text, '（二维码）')
            self.assertAlmostEqual(regions[0]['bbox'][2], .25, places=3)

    def test_mixed_and_seal(self):
        text, regions = self.convert([('text', '正文☐是' + '□'*9, [0, 0, 80, 80]),
                                      ('seal', '公章', [0, 0, 20, 20])],
                                     [[0, .6, .2, .8], [0, 0, .2, .2]])
        self.assertEqual(text, '（二维码）\n\n正文☐是\n\n（二维码）\n\n（印章）公章')
        self.assertAlmostEqual(regions[2]['bbox'][1], 599/999)

    def test_no_match_and_rotation(self):
        rows = [('text', '上文', [0, 0, 30, 10]), ('text', '下文☐', [0, 40, 40, 55])]
        self.assertEqual(self.convert(rows, [[0, .25, .2, .45]])[0], '上文\n\n（二维码）\n\n下文☐')
        self.assertEqual(self.convert([('image', '杂字', [0, 0, 20, 20])], [[.8, 0, 1, .2]], 90)[0], '（二维码）')

    def test_boundaries_and_seal(self):
        code = [[0, 0, .2, .2]]
        for label in ('text', 'seal', 'image'):
            content = '批准'
            text, _ = self.convert([(label, content, [0, 0, 20, 20])], code)
            self.assertEqual(text.count('（二维码）'), 1)
            self.assertEqual(content in text, label != 'image')
        self.assertEqual(self.convert([('image', '图', [8, 0, 38, 20])], code)[0], '（二维码）')
        self.assertIn('图', self.convert([('image', '图', [9, 0, 39, 20])], code)[0])
        self.assertIn('图', self.convert([('image', '图', [0, 0, 60, 20])], code)[0])

    def test_same_code_in_nested_blocks(self):
        rows = [('text', '正文' + '█' * 9, [0, 0, 60, 60]), ('image', '图', [0, 0, 20, 20])]
        self.assertEqual(self.convert(rows, [[0, 0, .2, .2]])[0], '正文\n\n（二维码）')

    def test_empty_blocks(self):
        self.assertEqual(self.convert([], [[0, 0, .2, .2]])[0], '（二维码）')

    def test_private_metadata(self):
        data = dict(image='data:image/png;base64,AA==')
        self.assertEqual(layout_client.request_body(data),
                         layout_client.request_body(dict(data, _qr_boxes=[[0, 0, 1, 1]])))


class OrdinaryQR(unittest.TestCase):
    def test_tokens(self):
        from server import qr_codes
        for token in ('[QRCODE]', 'Q R CODE', '（qrcode）', '《QrCoDe》', '（二维码）'):
            self.assertEqual(qr_codes.restore('甲'+token+' QRCODE乙QRCODE', 1, 7), '甲（二维码）乙')
        with self.assertLogs('server.qr_codes', 'INFO') as logs:
            self.assertEqual(qr_codes.restore('正文', 1, 7), '正文')
        self.assertIn('7', logs.output[0])
        self.assertNotIn('正文', logs.output[0])
        self.assertEqual(qr_codes.restore('QRCODE', 0, 7), 'QRCODE')

    @patch.object(pdf_render, 'available', return_value=True)
    def test_prompt_scope(self, available):
        from server import qr_codes
        cfg = SimpleNamespace(**dict(DEFAULTS, prompt='转写', model='glm-4.6v-flash'))
        worker = QueueWorker(None, None, cfg)
        with patch('server.queue_worker.recognize', return_value=('原文', 'stop', {})) as call:
            worker._recognize(dict(image='raw'), 3, worker.slots, raw=True, config=cfg)
            self.assertEqual(call.call_args[0][2].prompt, '转写')
            worker._recognize(dict(image='raw', _qr_boxes=[]), 3, worker.slots, raw=True, config=cfg)
            self.assertEqual(call.call_args[0][2].prompt, '转写\n' + qr_codes.RULE)
        self.assertEqual(cfg.prompt, '转写')
        for model, prompt, protocol in [('PaddleOCR-VL', '转写', 'openai'), ('special', 'OCR:', 'openai'),
                                        ('layout', '转写', 'paddlex_layout')]:
            cfg.model, cfg.prompt, cfg.protocol = model, prompt, protocol
            self.assertEqual(qr_codes.ordinary_config(cfg).prompt, prompt)

    def test_off(self):
        from server import qr_codes
        with patch.object(pdf_render, 'available', return_value=False):
            cfg = SimpleNamespace(**dict(DEFAULTS, model='Qwen3-VL', prompt='转写'))
            self.assertEqual(qr_codes.ordinary_config(cfg).prompt, '转写')
            self.assertEqual(qr_codes.prepare(b'x', 'image/png'), (b'x', 'image/png', None, []))

    @unittest.skipUnless(pdf_render.available(), 'image adapter unavailable')
    def test_detect_original_and_remap(self):
        from server import image_trim, qr_codes
        fixture = test_qr_detect.QRTests()
        fixture.setUp()
        page = fixture.image.new('L', (800, 600), 255)
        page.paste(fixture.code(), (235, 120))
        stream = io.BytesIO()
        page.save(stream, 'PNG')
        with patch.object(qr_detect, 'detect', wraps=qr_detect.detect) as detect:
            _, _, frame, boxes = qr_codes.prepare(stream.getvalue(), 'image/png')
        self.assertEqual(detect.call_count, 1)
        self.assertEqual(detect.call_args[0][0].size, page.size)
        self.assertIsNotNone(frame)
        restored = image_trim.map_regions([dict(bbox=boxes[0])], frame)[0]['bbox']
        self.assertEqual(restored, qr_detect.detect(page)[0]['box'])

    @unittest.skipUnless(pdf_render.available(), 'image adapter unavailable')
    def test_mask_and_strips(self):
        from server import qr_codes
        self.assertEqual(qr_codes.prepare(b'invalid', 'image/png'), (b'invalid', 'image/png', None, []))
        fixture = test_qr_detect.QRTests()
        fixture.setUp()
        stream = io.BytesIO()
        fixture.code().save(stream, 'PNG')
        raw = stream.getvalue()
        masked, mime, frame, boxes = qr_codes.prepare(raw, 'image/png', trim=False)
        self.assertEqual(len(boxes), 1)
        self.assertEqual(qr_detect.detect_bytes(masked), [])
        self.assertEqual(len(qr_detect.detect_bytes(raw)), 1)
        self.assertEqual(qr_codes.prepare(raw, mime, mask=False, trim=False)[0], raw)
        self.assertEqual(qr_codes.prepare(raw, mime, mock=True), (raw, mime, None, []))
        cfg = SimpleNamespace(**dict(DEFAULTS, model='Qwen3-VL', prompt='转写'))
        worker = QueueWorker(None, None, cfg)
        payload = dict(image='data:image/png;base64,' + base64.b64encode(raw).decode(), request_id='7')
        def fake(data, size, config, mock):
            self.assertEqual(base64.b64decode(data['image'].split(',')[1]), masked)
            self.assertEqual(config.prompt.count('QRCODE'), 1)
            return 'QRCODE', 'stop', {}
        with patch('server.queue_worker.recognize', fake):
            self.assertEqual(worker.region(payload, len(raw))[0], '（二维码）')
            self.assertEqual(worker.split([payload]*2, [len(raw)]*2, cfg)[0].count('（二维码）'), 2)
        self.assertEqual(cfg.prompt, '转写')
