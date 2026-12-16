"""Synthetic finder tests, independent of QR encoders."""
import io
import random
import unittest
from unittest.mock import patch

from server import pdf_render, qr_detect


@unittest.skipUnless(pdf_render.available(), "PDF image adapter unavailable")
class QRTests(unittest.TestCase):
    def setUp(self):
        self.image = pdf_render.image_module()

    def code(self, m=5):
        rng = random.Random(67)
        im = self.image.new("L", (25*m, 25*m), 255)
        for y in range(25):
            for x in range(25):
                black = rng.randrange(2)
                for u, v in [(3, 3), (21, 3), (3, 21)]:
                    radius = max(abs(x-u), abs(y-v))
                    if radius <= 4:
                        black = radius in (0, 1, 3)
                if black:
                    im.paste(0, (x*m, y*m, (x+1)*m, (y+1)*m))
        return im

    def test_modes_and_bytes(self):
        page = self.image.new("L", (400, 300), 255)
        page.paste(self.code(), (40, 75))
        for mode in ("1", "RGB", "RGBA", "P", "L"):
            result, = qr_detect.detect(page.convert(mode))
            self.assertIsInstance(result["score"], float)
            self.assertEqual(len(result["box"]), 4)
            for value, expected in zip(result["box"], [.1, .25, .4125, 2/3]):
                self.assertAlmostEqual(value, expected, delta=.02)
        stream = io.BytesIO()
        page.save(stream, "PNG")
        self.assertEqual(qr_detect.detect_bytes(stream.getvalue()), [result])
        with self.assertLogs(level="WARNING"):
            self.assertEqual(qr_detect.detect_bytes(b"invalid"), [])

    def test_rotation(self):
        for angle in (13, 36, 45, 109, 273):
            with self.subTest(angle=angle):
                im = self.code().rotate(angle, expand=True, fillcolor=255)
                result, = qr_detect.detect(im)
                for value, expected in zip(result["box"], [0, 0, 1, 1]):
                    self.assertAlmostEqual(value, expected, delta=.06)

    def test_large_and_adjacent(self):
        page = self.image.new("L", (900, 800), 255)
        page.paste(self.code(8), (75, 281))
        page.paste(self.code(8), (75+2*144, 281-144))
        self.assertEqual(len(qr_detect.detect(page)), 2)
        for m in (7, 8, 11):
            page = self.image.new("L", (900, 800), 255)
            page.paste(self.code(m), (129, 346))
            self.assertEqual(len(qr_detect.detect(page)), 1)

    def test_dotted_code(self):
        im = self.code(10)
        for j in range(25):
            for i in range(25):
                if (i < 8 and (j < 8 or j >= 17)) or (i >= 17 and j < 8):
                    continue
                x, y = i*10, j*10
                im.paste(255, (x, y, x+10, y+2))
                im.paste(255, (x, y, x+2, y+10))
                im.paste(255, (x+8, y, x+10, y+10))
                im.paste(255, (x, y+8, x+10, y+10))
        self.assertEqual(len(qr_detect.detect(im)), 1)

    def test_two(self):
        page = self.image.new("L", (900, 600), 255)
        page.paste(self.code(2), (13, 33))
        page.paste(self.code(8), (500, 200))
        self.assertEqual(len(qr_detect.detect(page)), 2)

    def test_empty_and_boxes(self):
        im = self.image.new("L", (600, 200), 255)
        self.assertEqual(qr_detect.detect(im), [])
        for x in range(0, 580, 30):
            im.paste(0, (x, 10, x+20, 30))
            im.paste(255, (x+2, 12, x+18, 28))
        self.assertEqual(qr_detect.detect(im), [])

    def test_disabled(self):
        with patch.object(pdf_render, "available", return_value=False):
            self.assertEqual(qr_detect.detect(None), [])
            self.assertEqual(qr_detect.detect_bytes(b""), [])
