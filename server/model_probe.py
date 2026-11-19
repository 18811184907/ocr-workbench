"""Bounded connectivity probe shared by the CLI and administrator API."""
import base64
import json
import struct
import time
import zlib
from types import SimpleNamespace

if __package__:
    from .ocr_client import ServiceError, recognize
else:
    from ocr_client import ServiceError, recognize


def sample_png():
    glyphs = {'O': ['01110','10001','10001','10001','10001','10001','01110'],
              'C': ['01111','10000','10000','10000','10000','10000','01111'],
              'R': ['11110','10001','10001','11110','10100','10010','10001'],
              ' ': ['00000'] * 7,
              '2': ['01110','10001','00001','00010','00100','01000','11111'],
              '0': ['01110','10001','10011','10101','11001','10001','01110'],
              '6': ['01110','10000','10000','11110','10001','10001','01110']}
    width, height, scale = 200, 60, 3
    pixels = [bytearray([255] * width) for _ in range(height)]
    for index, char in enumerate('OCR 2026'):
        for y, line in enumerate(glyphs[char]):
            for x, bit in enumerate(line):
                if bit == '1':
                    for dy in range(scale):
                        for dx in range(scale):
                            pixels[18 + y * scale + dy][28 + index * 18 + x * scale + dx] = 0
    def chunk(kind, value):
        return struct.pack('!I', len(value)) + kind + value + struct.pack('!I', zlib.crc32(kind + value) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('!2I5B', width, height, 8, 0, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(b''.join(b'\0' + bytes(row) for row in pixels))) + chunk(b'IEND', b''))


def scrub(value, config, limit):
    text = str(value)
    secrets = [config.api_key] + list(getattr(config, 'extra_headers', {}).values())
    for secret in sorted((s for s in secrets if s), key=len, reverse=True):
        text = text.replace(secret, '***')
    return text[:limit]


def probe_model(config, transport=None):
    started = time.monotonic()
    if hasattr(config, 'snapshot'):
        config = config.snapshot()
    probe = SimpleNamespace(**vars(config))
    probe.max_tokens, probe.upstream_retries = 64, 0
    probe.timeout_seconds = min(15, config.timeout_seconds)
    probe.extra_body = dict(getattr(probe, 'extra_body', {}))
    probe.extra_body.pop('max_tokens', None)
    if 'max_completion_tokens' in probe.extra_body:
        probe.extra_body.update(max_completion_tokens=64, max_tokens=None)
    raw = sample_png()
    image = 'data:image/png;base64,' + base64.b64encode(raw).decode('ascii')
    result = dict(passed=False, endpoint=config.api_url)
    try:
        text, _, _ = (transport or recognize)(dict(image=image, filename='connectivity.png', page=1, pages=1,
                                     request_id='check'), len(raw), probe, False)
        result.update(passed=True, sample_text=scrub(text, config, 200))
    except ServiceError as exc:
        result['code'] = exc.code
        if hasattr(exc, 'http_status'):
            result['http_status'] = exc.http_status
            body = exc.upstream_body.decode('utf-8', errors='replace')
            try:
                value = json.loads(body)
                body = (value.get('error', {}).get('message') if isinstance(value.get('error'), dict) else None) or value.get('message') or body
            except (ValueError, AttributeError):
                pass
            result['upstream_message'] = scrub(body, config, 300)
    except Exception:
        # Never expose transport exception messages or credentials.
        result['code'] = 'UPSTREAM_UNREACHABLE'
    result['endpoint'] = scrub(result['endpoint'], config, 500)
    result['latency_ms'] = int((time.monotonic() - started) * 1000)
    return result
