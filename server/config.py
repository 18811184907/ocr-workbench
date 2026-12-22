"""Validated, dependency-free configuration."""
import json
import math
import os
import sys
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlsplit

DEFAULTS = dict(api_url='', api_key='', model='PaddleOCR-VL-1.6', prompt='OCR:',
                max_tokens=4096, timeout_seconds=180, max_concurrency=4,
                queue_wait_seconds=300, max_image_bytes=15728640, upstream_retries=1,
                max_pages=500, max_file_bytes=314572800, host='127.0.0.1', port=8765,
                data_dir=str(Path('/var/lib/ocr-workbench') if sys.platform.startswith('linux')
                             else Path(__file__).resolve().parent.parent / 'data'),
                cookie_secure=False, trusted_proxy=False, mock=False,
                max_region_concurrency=1, max_documents_per_batch=200,
                max_pages_per_batch=2000, min_free_disk_mb=1024,
                max_connections=128, body_timeout_seconds=60, header_timeout_seconds=15,
                service_user='ocr')
DEFAULTS.update(pdf_long_edge=2000, image_long_edge=2560, image_retention_days=90,
                pdf_split_concurrency=1,
                session_idle_minutes=30, password_min_length=8, password_require_mix=True)
DEFAULTS.update(classify_enabled=True, classify_model_id=-1, classify_threshold=80,
                classify_option_min=10, classify_timeout=15, classify_await_minutes=1)
# 页识别并发上限（全局、内置模型、按模型、对外接口同时识别页数共用；队列按此数开工作线程）。
MAX_CONCURRENCY = 128

CLASSIFY_LIMITS = {'classify_model_id': (-1, 2147483647), 'classify_threshold': (50, 99),
                   'classify_option_min': (0, 50), 'classify_timeout': (5, 120),
                   'classify_await_minutes': (0, 1440), 'layout_model_id': (-1, 2147483647),
                   'loop_fallback_model_id': (-1, 2147483647), 'table_retry_limit': (0, 3), 'band_retry_depth': (0, 2),
                   'recheck_model_id': (-1, 2147483647), 'export_merge_limit': (2, 100)}
# 契约修订 23：复杂版面模式所用的版面分析服务（-1 未启用）与失败回退。
# 契约修订 24：版面分析失败不静默降级（默认关闭回退）；首次启动补建预置九类材料。
DEFAULTS.update(loop_fallback_model_id=-1, statement_check=True, financial_check=True)
# 契约修订 29：版面分析表格缺失或报表勾稽不通过时，用增强图重识别的最多次数（0 不重试）。
DEFAULTS.update(table_retry_limit=3)
# 契约修订 31：常规识别输出过长或循环时分条带重识别，失败条带再对半切的最多层数（0 不分条带）。
DEFAULTS.update(band_retry_depth=2)
# 契约修订 41：一次合并导出的材料数上限。
DEFAULTS.update(export_merge_limit=20)
# 契约修订 30：财务报表勾稽不符时局部复核所用模型（-1 不启用；须为能按提示词作答的视觉模型）。
DEFAULTS.update(recheck_model_id=-1)
DEFAULTS.update(layout_model_id=-1, layout_fallback=False, layout_orientation=True, layout_seal=True,
                layout_image_ocr=True, layout_keep_header=True, layout_keep_footer=True,
                layout_keep_number=False, seed_categories=True)
DEFAULTS.update(db_backend='sqlite', mysql_host='127.0.0.1', mysql_port=3306,
                mysql_user='', mysql_password='', mysql_database='', mysql_ssl=True,
                mysql_ssl_ca='', mysqldump_path='')
ENV = dict(api_url='OCR_API_URL', api_key='OCR_API_KEY', model='OCR_MODEL',
           prompt='OCR_PROMPT', max_tokens='OCR_MAX_TOKENS', timeout_seconds='OCR_TIMEOUT',
           max_concurrency='OCR_MAX_CONCURRENCY', queue_wait_seconds='OCR_QUEUE_WAIT',
           max_image_bytes='OCR_MAX_IMAGE_BYTES', upstream_retries='OCR_RETRIES')
ENV.update({key: 'OCR_' + key.upper() for key in DEFAULTS if key not in ENV})
DEFAULT_PATH = (Path('/etc/ocr-workbench/config.json') if sys.platform.startswith('linux')
                else Path(__file__).resolve().parent.parent / 'config.json')


def load_config(path=None, environ=None):
    if path is not None and not os.path.exists(path):
        raise ValueError('配置文件不存在：' + str(path))
    values = DEFAULTS.copy()
    file_keys = set()
    if path is None and DEFAULT_PATH.exists():
        path = DEFAULT_PATH
    if path is not None and os.path.exists(path):
        try:
            with open(path, encoding='utf-8-sig') as source:
                data = json.load(source)
        except (OSError, ValueError) as exc:
            raise ValueError('无法读取配置文件') from exc
        if not isinstance(data, dict):
            raise ValueError('配置文件必须为 JSON 对象')
        values.update({key: data[key] for key in DEFAULTS if key in data})
        file_keys.update(key for key in DEFAULTS if key in data)
        for alias, key in [('timeout', 'timeout_seconds'), ('retries', 'upstream_retries')]:
            if alias in data and key not in data:
                values[key] = data[alias]
                file_keys.add(key)
    env = os.environ if environ is None else environ
    for key, variable in ENV.items():
        if variable in env:
            values[key] = env[variable]
    for key in DEFAULTS:
        generic = 'OCR_' + key.upper()
        if generic in env:
            values[key] = env[generic]
    for key, default in DEFAULTS.items():
        value = values[key]
        if isinstance(default, bool):
            if isinstance(value, str) and value.lower() in ('true', 'false', '1', '0'):
                value = value.lower() in ('true', '1')
            if type(value) is not bool:
                raise ValueError(key + ' 必须为布尔值')
            values[key] = value
            continue
        if isinstance(default, str):
            if not isinstance(value, str):
                raise ValueError(key + ' 必须为字符串')
            continue
        try:
            number = float(value)
            if isinstance(value, bool) or not math.isfinite(number):
                raise ValueError()
            minimum = 0 if key in ('queue_wait_seconds', 'upstream_retries') else 1e-9
            if key in CLASSIFY_LIMITS:
                minimum, maximum = CLASSIFY_LIMITS[key]
                if number > maximum:
                    raise ValueError()
            if number < minimum:
                raise ValueError()
            if key not in ('timeout_seconds', 'queue_wait_seconds'):
                if not number.is_integer():
                    raise ValueError()
                number = int(number)
            values[key] = number
        except (ValueError, TypeError, OverflowError) as exc:
            if key in CLASSIFY_LIMITS:
                raise ValueError('{} 必须为 {}–{} 的整数'.format(key, *CLASSIFY_LIMITS[key])) from exc
            raise ValueError(key + ' 必须为有效的非负数（容量及超时必须大于零，计数必须为整数）') from exc
    if not 1 <= values['port'] <= 65535:
        raise ValueError('port 必须为 1–65535')
    if values['db_backend'] not in ('sqlite', 'mysql'):
        raise ValueError('db_backend 必须为 sqlite 或 mysql')
    if not 1 <= values['mysql_port'] <= 65535:
        raise ValueError('mysql_port 必须为 1–65535')
    if values['db_backend'] == 'mysql' and not all(
            values[key].strip() for key in ('mysql_user', 'mysql_database')):
        raise ValueError('MySQL user 和 database 不能为空')
    if not values['data_dir'] or not values['host']:
        raise ValueError('data_dir 和 host 不能为空')
    if values['api_url']:
        try:
            parts = urlsplit(values['api_url'])
            if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.fragment
                    or parts.username is not None or parts.password is not None
                    or len(values['api_url']) > 500):
                raise ValueError()
            parts.port
        except ValueError as exc:
            raise ValueError('api_url 必须为有效的 HTTP/HTTPS 地址') from exc
    result = SimpleNamespace(**values)
    result._file_keys = file_keys
    result._env_keys = {key for key, variable in ENV.items()
                        if variable in env or 'OCR_' + key.upper() in env}
    return result
