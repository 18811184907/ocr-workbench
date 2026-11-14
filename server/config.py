"""Validated, dependency-free configuration."""
import json
import math
import os
from types import SimpleNamespace
from urllib.parse import urlsplit

DEFAULTS = dict(api_url='', api_key='', model='PaddleOCR-VL-1.6', prompt='OCR:',
                max_tokens=4096, timeout_seconds=180, max_concurrency=2,
                queue_wait_seconds=300, max_image_bytes=15728640, upstream_retries=1)
ENV = dict(api_url='OCR_API_URL', api_key='OCR_API_KEY', model='OCR_MODEL',
           prompt='OCR_PROMPT', max_tokens='OCR_MAX_TOKENS', timeout_seconds='OCR_TIMEOUT',
           max_concurrency='OCR_MAX_CONCURRENCY', queue_wait_seconds='OCR_QUEUE_WAIT',
           max_image_bytes='OCR_MAX_IMAGE_BYTES', upstream_retries='OCR_RETRIES')


def load_config(path=None, environ=None):
    if path is not None and not os.path.exists(path):
        raise ValueError('配置文件不存在：' + str(path))
    values = DEFAULTS.copy()
    if path is not None and os.path.exists(path):
        try:
            with open(path, encoding='utf-8-sig') as source:
                data = json.load(source)
        except (OSError, ValueError) as exc:
            raise ValueError('无法读取配置文件') from exc
        if not isinstance(data, dict):
            raise ValueError('配置文件必须为 JSON 对象')
        values.update({key: data[key] for key in DEFAULTS if key in data})
    env = os.environ if environ is None else environ
    for key, variable in ENV.items():
        if variable in env:
            values[key] = env[variable]
    for key, default in DEFAULTS.items():
        value = values[key]
        if isinstance(default, str):
            if not isinstance(value, str):
                raise ValueError(key + ' 必须为字符串')
            continue
        try:
            number = float(value)
            if isinstance(value, bool) or not math.isfinite(number):
                raise ValueError()
            minimum = 0 if key in ('queue_wait_seconds', 'upstream_retries') else 1e-9
            if number < minimum:
                raise ValueError()
            if key not in ('timeout_seconds', 'queue_wait_seconds'):
                if not number.is_integer():
                    raise ValueError()
                number = int(number)
            values[key] = number
        except (ValueError, TypeError, OverflowError) as exc:
            raise ValueError(key + ' 必须为有效的非负数（容量及超时必须大于零，计数必须为整数）') from exc
    if values['api_url']:
        try:
            parts = urlsplit(values['api_url'])
            if parts.scheme not in ('http', 'https') or not parts.hostname or parts.fragment:
                raise ValueError()
            parts.port
        except ValueError as exc:
            raise ValueError('api_url 必须为有效的 HTTP/HTTPS 地址') from exc
    return SimpleNamespace(**values)
