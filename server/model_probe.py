"""Bounded connectivity probe shared by the CLI and administrator API."""
import time
from types import SimpleNamespace

if __package__:
    from .ocr_client import ServiceError, recognize
else:
    from ocr_client import ServiceError, recognize


def probe_model(config, transport=None):
    started = time.monotonic()
    if hasattr(config, 'snapshot'):
        config = config.snapshot()
    if config.mock:
        return dict(passed=True, latency_ms=0)
    probe = SimpleNamespace(**vars(config))
    probe.max_tokens, probe.upstream_retries = 1, 0
    probe.timeout_seconds = min(10, config.timeout_seconds)
    image = ('data:image/png;base64,'
             'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jP1sAAAAASUVORK5CYII=')
    result = dict(passed=False)
    try:
        (transport or recognize)(dict(image=image, filename='connectivity.png', page=1, pages=1,
                                     request_id='check'), 68, probe, False)
        result['passed'] = True
    except ServiceError as exc:
        result['code'] = exc.code
    except Exception:
        # Never expose transport exception messages or credentials.
        result['code'] = 'UPSTREAM_UNREACHABLE'
    result['latency_ms'] = int((time.monotonic() - started) * 1000)
    return result
