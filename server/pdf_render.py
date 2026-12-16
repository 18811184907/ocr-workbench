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
