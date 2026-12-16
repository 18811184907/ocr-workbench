"""Prepare an in-memory OCR image. No QR payload is read or stored."""
import base64
import copy
import io
import logging
import re

from . import image_trim, pdf_render, qr_detect
from .tidy import CODE_MARK, mark_codes

LOG = logging.getLogger(__name__)
RULE = ('图中印有“QRCODE”字样的方框是已遮盖的二维码，写成（二维码）。'
        '不得推测二维码或条形码的编码内容。二维码写（二维码），条形码写（条形码），'
        '两者不得混淆。不得写出原图中不存在的文字。')
_WORD = r'(?<![a-z0-9_])q\s*r\s*c\s*o\s*d\s*e(?![a-z0-9_])'
_TOKEN = re.compile('|'.join(re.escape(a) + r'\s*' + _WORD + r'\s*' + re.escape(b)
                             for a, b in ('()', '（）', '[]', '【】', '《》', '〈〉', '［］'))
                    + '|' + _WORD + '|' + CODE_MARK, re.I)


def ordinary_config(config):
    model = getattr(config, 'model', '').lower()
    prompt = getattr(config, 'prompt', '')
    if (config.mock or not pdf_render.available() or getattr(config, 'protocol', '') == 'paddlex_layout'
            or 'ocr' in model or not prompt or RULE in prompt
            or re.fullmatch(r'\s*[\w -]+:\s*', prompt, re.ASCII | re.I)):
        return config
    result = copy.copy(config)
    result.prompt = prompt + '\n' + RULE
    return result


def restore(text, count, page_id):
    if not count:
        return text
    # Before grounding.render so all character offsets reflect the final text.
    text = mark_codes(text)
    result = []
    seen = 0
    end = None
    for match in _TOKEN.finditer(text):
        gap = text[end:match.start()]
        if end is None or gap.strip():
            result.append(gap)
            if seen < count:
                result.append(CODE_MARK)
                seen += 1
        end = match.end()
    result.append(text[end:])
    if seen < count:
        LOG.info('qr_placeholder_missing page_id=%s missing=%s', page_id, count - seen)
    return "".join(result)


def _masked(page, mime, codes):
    image = pdf_render.image_module()
    fonts = pdf_render.font_module()
    font = getattr(fonts, 'load_default_imagefont', fonts.load_default)()
    glyph = font.getmask('QRCODE', mode='1')
    stamp = image.frombytes('L', glyph.size, bytes(glyph))
    stamp = stamp.point(lambda v: 255 - v)
    output = page.convert('RGBA' if 'A' in page.getbands() or 'transparency' in page.info else 'RGB')
    w, h = output.size
    for code in codes:
        x, y, r, b = [round(v*n) for v, n in zip(code['box'], (w, h, w, h))]
        pad = max(1, round(code['module']))
        output.paste('white', (max(0, x-pad), max(0, y-pad), min(w, r+pad), min(h, b+pad)))
        width = max(1, round((r-x)*.7))
        height = max(1, round(width*stamp.height/stamp.width))
        output.paste(stamp.resize((width, height), image.Resampling.NEAREST),
                     ((x+r-width)//2, (y+b-height)//2))
    return image_trim.encode(output, mime)


def prepare(raw, mime, trim=True, mask=True, mock=False, fallback=None):
    """Return bytes, MIME, original-relative crop and sent-image-relative boxes."""
    unchanged = raw, mime, None, []
    if mock or not pdf_render.available():
        return unchanged
    try:
        with pdf_render.image_module().open(io.BytesIO(raw)) as source:
            source.load()
            # Cropping changes the detector's sampling scales, especially for tiny codes.
            codes = qr_detect.detect(source)
            page, frame = image_trim.crop(source) if trim else (source, None)
            if frame and codes:
                x, y, w, h = frame
                mapped = [dict(c, box=[(a-x)/w, (b-y)/h, (r-x)/w, (d-y)/h])
                          for c in codes for a, b, r, d in [c['box']]]
                if all(0 <= v <= 1 for c in mapped for v in c['box']):
                    codes = mapped
                else:
                    page, frame = source, None
            if codes and mask:
                raw, mime = _masked(page, mime, codes)
            else:
                if frame:
                    raw, mime = image_trim.encode(page, mime)
                if codes and fallback is not None:
                    # Keep only encoded bytes across a potentially slow layout call.
                    fallback['masked'] = _masked(page, mime, codes)
            return raw, mime, frame, [code['box'] for code in codes]
    except Exception as exc:
        LOG.warning('qr_prepare_skipped error=%s', type(exc).__name__)
        return unchanged


def data_url(raw, mime):
    return 'data:{};base64,{}'.format(mime, base64.b64encode(raw).decode('ascii'))


def prepare_region(data, size):
    if not pdf_render.available() or not data.get('image'):
        return data, size, []
    header, encoded = data['image'].split(';base64,', 1)
    raw, mime, _, boxes = prepare(base64.b64decode(encoded), header[5:], trim=False)
    if boxes:
        data = dict(data, image=data_url(raw, mime))
    return data, len(raw) if boxes else size, boxes
