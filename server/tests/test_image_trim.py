"""识别前自动裁白边：原件不动，只裁发给模型的图，坐标换回原图比例。"""
import base64
import io
import time
import unittest

from server import image_trim, pdf_render
from test_models import upstream
import test_strategy
import test_v2

HAS_PIL = pdf_render.available()


def margin_png(size=(1000, 800), box=(400, 300, 600, 500)):
    image_module = pdf_render.image_module()
    image = image_module.new('RGB', size, 'white')
    image.paste((20, 20, 20), box)
    buffer = io.BytesIO()
    image.save(buffer, 'PNG')
    return buffer.getvalue()


def image_size(raw):
    with pdf_render.image_module().open(io.BytesIO(raw)) as image:
        return image.size


class ContentBoxTests(unittest.TestCase):
    def test_blank_and_full_pages_are_not_trimmed(self):
        self.assertIsNone(image_trim.content_box([0] * 100, [0] * 100))
        self.assertIsNone(image_trim.content_box([100] * 100, [100] * 100))

    def test_map_regions_back_to_original(self):
        regions = [dict(start=0, end=2, bbox=[0, 0, 1, .5])]
        mapped = image_trim.map_regions(regions, (.25, .5, .5, .4))
        self.assertEqual(mapped[0]['bbox'], [.25, .5, .75, .7])
        self.assertIs(image_trim.map_regions(regions, None), regions)
        self.assertIsNone(image_trim.map_regions(None, (.1, .1, .5, .5)))


@unittest.skipUnless(HAS_PIL, 'Pillow 不可用时不裁白边')
class TrimTests(unittest.TestCase):
    def test_trims_margins_keeps_png(self):
        raw, mime, frame = image_trim.trim(margin_png(), 'image/png')
        self.assertEqual(mime, 'image/png')
        width, height = image_size(raw)
        self.assertLess(width, 300)
        self.assertLess(height, 300)
        self.assertAlmostEqual(frame[0], .4, delta=.02)
        self.assertAlmostEqual(frame[1], .375, delta=.02)

    def test_no_trim_when_content_fills_page_or_bytes_broken(self):
        self.assertIsNone(image_trim.trim(margin_png(box=(10, 10, 990, 790)), 'image/png'))
        self.assertIsNone(image_trim.trim(b'not an image', 'image/png'))


@unittest.skipUnless(HAS_PIL, 'Pillow 不可用时不裁白边')
class WorkerTrimTests(unittest.TestCase):
    request = test_v2.V2Test.request
    login = test_v2.V2Test.login
    call = test_v2.V2Test.call
    get_document = test_v2.V2Test.get_document
    adm = test_strategy.StrategyHTTPTest.adm
    settle = test_strategy.StrategyHTTPTest.settle
    create = test_strategy.StrategyHTTPTest.create

    def setUp(self):
        test_v2.V2Test.setUp(self)
        self.admin_cookie = self.login('admin')

    def test_model_gets_trimmed_image_original_untouched_regions_mapped(self):
        original = margin_png()
        grounded = '<|ref|>text<|/ref|>\n<|det|>[[0,0,999,999]]<|/det|>\n汇票'
        with upstream(message=test_strategy.reply(grounded)) as (url, calls):
            model = self.adm('POST', '/api/admin/models', dict(name='甲', protocol='openai', base_url=url,
                                                               model='a'))['model']
            self.adm('POST', '/api/admin/categories', dict(name='票据凭证', model_id=model['id']))
            self.server.application.config.base.mock = False
            doc = self.create('bill.png', '票据凭证')
            path = '/api/documents/{}/pages/1/image'.format(doc['id'])
            status, body, _ = self.call('PUT', path, raw=original, mime='image/png')
            self.assertEqual(status, 200, body)
            page = self.settle(doc)['pages'][0]

        self.assertEqual(page['text'], '汇票')
        content = calls[0][2]['messages'][-1]['content']
        url = next(part['image_url']['url'] for part in content if part.get('type') == 'image_url')
        sent = base64.b64decode(url.split(',', 1)[1])
        self.assertLess(image_size(sent)[0], 300)
        status, stored, _ = self.call('GET', '/api/pages/{}/image'.format(page['id']))
        self.assertEqual(status, 200)
        self.assertEqual(stored, original)
        x0, y0, x1, y1 = page['regions'][0]['bbox']
        self.assertAlmostEqual(x0, .4, delta=.03)
        self.assertAlmostEqual(y0, .375, delta=.03)
        self.assertAlmostEqual(x1, .6, delta=.03)
        self.assertAlmostEqual(y1, .625, delta=.03)


if __name__ == '__main__':
    unittest.main()
