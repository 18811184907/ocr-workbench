"""Optional pypdfium2 + Pillow adapter for server-side PDF splitting.

Both packages are optional (shipped in the application's lib/ directory).  When they are
missing, available() is False and the browser keeps splitting PDFs with pdf.js.
Only this module and server/pdf_split.py import them.
"""
import logging

LOG = logging.getLogger('ocr.pdf')
_state = {}


def _load():
    if 'ok' not in _state:
        try:
            import pypdfium2
            from PIL import Image
            _state.update(ok=True, pdfium=pypdfium2, image=Image)
        except Exception as exc:  # ImportError, or a broken binary wheel
            _state.update(ok=False, error=type(exc).__name__)
            LOG.warning('server_pdf_unavailable error=%s', type(exc).__name__)
    return _state['ok']


def available():
    return _load()


def versions():
    if not _load():
        return dict(pypdfium2=None, Pillow=None)
    pdfium = _state['pdfium']
    version = getattr(pdfium, 'V_PYPDFIUM2', None) or getattr(pdfium, '__version__', None)
    return dict(pypdfium2=str(version) if version else None,
                Pillow=getattr(_state['image'], '__version__', None))


def image_module():
    _load()
    return _state['image']


def chops_module():
    _load()
    from PIL import ImageChops
    return ImageChops


def font_module():
    _load()
    from PIL import ImageFont
    return ImageFont


# 契约修订 29：识别用增强图。实测（2026-12-16，模糊资产负债表）版面服务对同一像素结果固定，
# 原图稳定缺表，轻微改动像素（重新压缩、对比度增强、放大）即可完整识别。只生成发送给模型的副本，原件不动。
ENHANCEMENTS = (('jpeg75', '重新压缩'), ('contrast', '对比度增强'), ('upscale', '放大 1.5 倍'))
UPSCALE_MAX_EDGE = 4096
# 契约修订 39：红章占页面的最小比例。实测红章页 0.3% 以上，黑白页为 0；彩色插图也会超过，须与表格异常同时出现才重读。
RED_SHARE = .002


def has_red(raw):
    """页面是否有成片红色（印章）；缺少依赖或图片无法打开时为 False。"""
    if not _load():
        return False
    import io
    try:
        with _state['image'].open(io.BytesIO(raw)) as source:
            image = source.convert('RGB')
        image.thumbnail((800, 800))
        red, green, blue = image.split()
        chops = chops_module()
        mask = chops.subtract(red, chops.lighter(green, blue)).point(lambda v: 255 if v >= 40 else 0)
        return mask.histogram()[255] >= RED_SHARE * image.width * image.height
    except Exception as exc:
        LOG.warning('red_check_failed error=%s', type(exc).__name__)
        return False


def enhance(raw, kind):
    """返回 kind 方式增强后的 JPEG 字节；缺少依赖、图片无法打开或该方式不适用时返回 None。"""
    if not _load():
        return None
    import io
    from PIL import ImageFilter, ImageOps
    image_module = _state['image']
    try:
        with image_module.open(io.BytesIO(raw)) as source:
            image = source.convert('RGB')
        quality = 92
        if kind == 'jpeg75':
            quality = 75
        elif kind == 'contrast':
            image = ImageOps.autocontrast(image.convert('L'), cutoff=1)
            image = image.filter(ImageFilter.UnsharpMask(2, 150, 3)).convert('RGB')
        elif kind == 'stamp':
            # 只取红色通道：红章接近白底，黑色字迹不变（契约修订 39）。
            image = image.split()[0].convert('RGB')
        elif kind == 'upscale':
            scale = min(1.5, float(UPSCALE_MAX_EDGE) / max(image.size))
            if scale < 1.1:
                return None
            image = image.resize((int(image.width * scale), int(image.height * scale)), image_module.LANCZOS)
        else:
            return None
        buffer = io.BytesIO()
        image.save(buffer, 'JPEG', quality=quality)
        return buffer.getvalue()
    except Exception as exc:  # 损坏或不支持的图片：放弃增强，不影响原结果
        LOG.warning('enhance_failed kind=%s error=%s', kind, type(exc).__name__)
        return None


def _upright(raw, angle):
    import io
    with _state['image'].open(io.BytesIO(raw)) as source:
        image = source.convert('RGB')
    # 版面服务的转正图 = 原页图逆时针转 angle 度（见 layout_client._unrotate），Pillow 的 rotate 也是逆时针。
    return image.rotate(angle, expand=True) if angle in (90, 180, 270) else image


def _jpeg(image, quality=92):
    import io
    buffer = io.BytesIO()
    image.save(buffer, 'JPEG', quality=quality)
    return buffer.getvalue()


def upright_jpeg(raw, angle=None):
    """契约修订 30：局部复核定位用的转正整页图，返回 (JPEG 字节, 宽, 高)；缺依赖或图片无法处理时返回 None。"""
    if not _load():
        return None
    try:
        image = _upright(raw, angle)
        return _jpeg(image), image.width, image.height
    except Exception as exc:
        LOG.warning('upright_failed error=%s', type(exc).__name__)
        return None


def band_jpeg(raw, angle, box, band=0.06, scale=2):
    """转正图上 box（0–1 相对坐标）所在行上下各扩 band 页高、左右各扩 1% 页宽的条带，放大 scale 倍后返回 JPEG。
    定位常差一到数行，条带留足余量，由复核模型按项目名找行。"""
    if not _load():
        return None
    try:
        image = _upright(raw, angle)
        width, height = image.size
        x0, y0, x1, y1 = box
        middle = (y0 + y1) / 2
        crop = image.crop((int(max(0.0, x0 - .01) * width), int(max(0.0, middle - band) * height),
                           int(min(1.0, x1 + .01) * width), int(min(1.0, middle + band) * height)))
        if crop.width < 8 or crop.height < 8:
            return None
        factor = min(float(scale), float(UPSCALE_MAX_EDGE) / max(crop.size))
        if factor > 1:
            crop = crop.resize((int(crop.width * factor), int(crop.height * factor)), _state['image'].LANCZOS)
        return _jpeg(crop)
    except Exception as exc:
        LOG.warning('band_failed error=%s', type(exc).__name__)
        return None


def ink_rows(raw):
    """契约修订 31：每行墨迹像素数，规则同浏览器 OCRMedia.rowInk（背景取灰度中位数，比背景暗 60 以上算墨迹）。
    返回 (宽, 高, 列表)；缺依赖或图片无法打开时返回 None。"""
    if not _load():
        return None
    import io
    try:
        with _state['image'].open(io.BytesIO(raw)) as source:
            image = source.convert('L')
        width, height = image.size
        histogram, middle, total, background = image.histogram(), (width * height + 1) // 2, 0, 0
        for background in range(256):
            total += histogram[background]
            if total >= middle:
                break
        limit = background - 60
        data = image.point([1 if value <= limit else 0 for value in range(256)]).tobytes()
        return width, height, [sum(data[y * width:(y + 1) * width]) for y in range(height)]
    except Exception as exc:
        LOG.warning('ink_rows_failed error=%s', type(exc).__name__)
        return None


def strip_jpeg(raw, top, bottom, scale=1.5):
    """整页宽、第 top 到 bottom 行（像素）的条带，放大 scale 倍（长边不超过 UPSCALE_MAX_EDGE）后返回 JPEG。"""
    if not _load():
        return None
    import io
    try:
        with _state['image'].open(io.BytesIO(raw)) as source:
            image = source.convert('RGB')
        crop = image.crop((0, max(0, int(top)), image.width, min(image.height, int(bottom))))
        if crop.width < 8 or crop.height < 8:
            return None
        factor = min(float(scale), float(UPSCALE_MAX_EDGE) / max(crop.size))
        if factor > 1:
            crop = crop.resize((int(crop.width * factor), int(crop.height * factor)), _state['image'].LANCZOS)
        return _jpeg(crop)
    except Exception as exc:
        LOG.warning('strip_failed error=%s', type(exc).__name__)
        return None


def open_document(path):
    if not _load():
        raise RuntimeError('缺少 PDF 依赖')
    return _state['pdfium'].PdfDocument(str(path))


def render(document, number, long_edge):
    """Render 1-based page `number` to an RGB Pillow image whose long edge is long_edge."""
    page = document[number - 1]
    try:
        width, height = page.get_size()
        scale = float(long_edge) / (max(float(width), float(height)) or 1.0)
        bitmap = page.render(scale=scale, fill_color=(255, 255, 255, 255))
        try:
            image = bitmap.to_pil()
            return image if image.mode == 'RGB' else image.convert('RGB')
        finally:
            bitmap.close()
    finally:
        page.close()


def classify_error(exc):
    text = str(exc)
    lowered = text.lower()
    if 'password' in lowered or 'encrypt' in lowered:
        return 'PDF_ENCRYPTED', 'PDF 已加密，请先解除密码保护'
    if isinstance(exc, ValueError) and '大小上限' in text:
        return 'PDF_SPLIT_FAILED', text
    if 'load document' in lowered or 'format' in lowered or 'file' in lowered:
        return 'PDF_INVALID', 'PDF 文件已损坏或格式不受支持'
    return 'PDF_SPLIT_FAILED', 'PDF 拆页失败：' + text[:200]
