"""识别前自动裁白边（2026-12-14）：原件保持上传时的样子，只在发给模型时裁掉四周的空白。

图片四周大片纯白或透明时，模型看图会把内容压得很小、认错数字（实测 2560×2560 白底中的汇票，
裁到约 1160×670 后收款人账号由错变对）。Pillow 经 pdf_render 取得（部署包 lib/ 自带，可选）；
缺失时不裁，照常识别。模型返回的坐标相对裁剪后的图，用 map_regions 换回原图比例。
"""
import io
import logging

from . import pdf_render

LOG = logging.getLogger('ocr.trim')
SAMPLE = 800          # 取样长边：只用来找内容框
WHITE = 235           # RGB 都不低于此值算空白
CLEAR = 16            # alpha 低于此值算透明
NOISE = .002          # 某行/列内容像素占比不超过千分之二视为噪点
KEEP = .85            # 裁后仍超过原图 85% 面积就不裁
PAD = .02             # 余量：内容长边的 2%


def content_box(rows, cols):
    """rows/cols 为取样图每行、每列的内容像素数；返回取样坐标下含余量的内容框或 None。"""
    height, width = len(rows), len(cols)
    row_min, col_min = max(1, width * NOISE), max(1, height * NOISE)
    ys = [y for y, n in enumerate(rows) if n > row_min]
    xs = [x for x, n in enumerate(cols) if n > col_min]
    if not ys or not xs:
        return None
    top, bottom, left, right = ys[0], ys[-1], xs[0], xs[-1]
    w, h = right - left + 1, bottom - top + 1
    if w < width * .05 and h < height * .05:
        return None
    pad = max(4, round(max(w, h) * PAD))
    x0, y0 = max(0, left - pad), max(0, top - pad)
    x1, y1 = min(width, right + 1 + pad), min(height, bottom + 1 + pad)
    if (x1 - x0) * (y1 - y0) > width * height * KEEP:
        return None
    return x0, y0, x1, y1


def _profile(image):
    """取样图的内容掩码按行、按列计数（用缩放求平均，避免逐像素 Python 循环）。"""
    Image = pdf_render.image_module()
    rgba = image.convert('RGBA')
    r, g, b, a = rgba.split()
    from_channel = lambda band: band.point(lambda v: 255 if v < WHITE else 0)  # noqa: E731
    ink = from_channel(r)
    for band in (g, b):
        ink = Image.composite(ink, from_channel(band), ink)  # 任一通道低于阈值即有内容
    ink = Image.composite(ink, Image.new('L', ink.size, 0), a.point(lambda v: 255 if v >= CLEAR else 0))
    width, height = ink.size
    rows = [v * width / 255 for v in ink.resize((1, height), Image.BOX).getdata()]
    cols = [v * height / 255 for v in ink.resize((width, 1), Image.BOX).getdata()]
    return rows, cols


def trim(raw, mime):
    """返回 (裁剪后的字节, mime, 框)；框为原图比例 (左, 上, 宽, 高)。不需要裁或无法裁时返回 None。"""
    if not pdf_render.available() or mime not in ('image/png', 'image/jpeg', 'image/webp'):
        return None
    try:
        Image = pdf_render.image_module()
        image = Image.open(io.BytesIO(raw))
        image.load()
        cropped, frame = crop(image)
        if frame:
            return (*encode(cropped, mime), frame)
        return None
    except Exception as exc:  # 图片损坏或库异常：不裁，照常识别
        LOG.warning('trim_skipped error=%s', type(exc).__name__)
        return None


def crop(image):
    width, height = image.size
    sample = image.copy()
    sample.thumbnail((SAMPLE, SAMPLE))
    box = content_box(*_profile(sample))
    if box is None:
        return image, None
    sx, sy = width / sample.size[0], height / sample.size[1]
    left, top = int(box[0] * sx), int(box[1] * sy)
    right, bottom = min(width, int(round(box[2] * sx))), min(height, int(round(box[3] * sy)))
    cropped = image.crop((left, top, right, bottom))
    return cropped, (left / width, top / height, (right - left) / width, (bottom - top) / height)


def encode(cropped, mime):
    Image = pdf_render.image_module()
    out = io.BytesIO()
    if mime == 'image/png':
        cropped.save(out, 'PNG')
    else:
        if cropped.mode not in ('RGB', 'L'):
            background = Image.new('RGB', cropped.size, 'white')
            background.paste(cropped, mask=cropped.convert('RGBA').split()[3])
            cropped = background
        cropped.save(out, 'JPEG', quality=92)
        mime = 'image/jpeg'
    return out.getvalue(), mime


def map_regions(regions, frame):
    """把相对裁剪图的坐标（0–1）换回原图比例。"""
    if not regions or not frame:
        return regions
    fx, fy, fw, fh = frame
    result = []
    for region in regions:
        x0, y0, x1, y1 = region['bbox']
        result.append(dict(region, bbox=[fx + x0 * fw, fy + y0 * fh, fx + x1 * fw, fy + y1 * fh]))
    return result
