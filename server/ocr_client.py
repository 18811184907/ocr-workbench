"""Image validation and OpenAI-compatible OCR transport."""
import base64
import binascii
import copy
import http.client
import json
import logging
import random
import re
import socket
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler

if __package__:
    from . import layout_client
else:
    import layout_client


class ServiceError(Exception):
    def __init__(self, code, message, status=502, retryable=False, details=None):
        super().__init__(message)
        self.code, self.message = code, message
        self.status, self.retryable = status, retryable
        self.details = details

    def response(self):
        error = dict(code=self.code, message=self.message, retryable=self.retryable)
        if self.details is not None:
            error['details'] = self.details
        return {'ok': False, 'error': error}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None



LOG = logging.getLogger('ocr.upstream')
RETRY_STATUSES = (429, 500, 502, 503, 504)


def _retry_after(exc):
    """Retry-After 只认秒数（0–30），其余形式按指数退避处理。"""
    value = (exc.headers.get('Retry-After') if exc.headers is not None else None) or ''
    return min(30, int(value)) if value.strip().isdigit() else None


def validate_page(data, config):
    if not isinstance(data, dict):
        raise ServiceError('BAD_REQUEST', '请求必须为对象', 400)
    for field in ('image', 'filename', 'request_id'):
        if not isinstance(data.get(field), str) or not data[field]:
            raise ServiceError('BAD_REQUEST', field + ' 未提供或无效', 400)
    page, pages = data.get('page'), data.get('pages')
    if (type(page) is not int or type(pages) is not int or
            not 1 <= page <= pages <= getattr(config, 'max_pages', 100)):
        raise ServiceError('BAD_REQUEST', '页码超出允许范围', 400)
    match = re.fullmatch(r'data:([^;,]+);base64,(.*)', data['image'], re.DOTALL)
    if not match:
        raise ServiceError('BAD_REQUEST', 'data URL 格式无效', 400)
    mime, encoded = match.groups()
    if mime not in ('image/png', 'image/jpeg', 'image/webp'):
        raise ServiceError('UNSUPPORTED_TYPE', '不支持的图片类型', 415)
    if len(encoded) * 3 // 4 - min(2, len(encoded) - len(encoded.rstrip('='))) > config.max_image_bytes:
        raise ServiceError('TOO_LARGE', '图片超过大小限制', 413)
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise ServiceError('BAD_REQUEST', 'base64 无效', 400) from exc
    if len(raw) > config.max_image_bytes:
        raise ServiceError('TOO_LARGE', '图片超过大小限制', 413)
    valid = {'image/png': raw.startswith(b'\x89PNG\r\n\x1a\n'),
             'image/jpeg': raw.startswith(b'\xff\xd8\xff'),
             'image/webp': raw.startswith(b'RIFF') and raw[8:12] == b'WEBP'}
    if not valid[mime]:
        raise ServiceError('UNSUPPORTED_TYPE', '文件头与图片类型不符', 415)
    return len(raw)


def recognize(data, size, config, mock=False):
    if hasattr(config, 'snapshot'):
        config = config.snapshot()
    protocol = getattr(config, 'protocol', 'openai')
    if mock:
        if 'classify_mock' in data:
            return data['classify_mock'], 'stop', {}
        if protocol == 'paddlex_layout':
            time.sleep(random.uniform(0.3, 1.2))
            if 'layout-broken' in data['filename']:
                raise ServiceError('UPSTREAM_TIMEOUT', '模拟版面分析超时', 504, True)
            return (layout_client.to_grounded(layout_client.mock_result(data['filename']), None,
                                              layout_client.skip_labels(config)), 'stop', None)
        time.sleep(random.uniform(0.3, 1.2))
        name = data['filename']
        if 'fail' in name:
            raise ServiceError('UPSTREAM_TIMEOUT', '模拟模型超时', 504, True)
        text = '【模拟识别结果，非模型输出】\n文件：{}\n页码：{}/{}\n图片字节数：{}'.format(
            name, data['page'], data['pages'], size)
        if 'table' in name:
            text = ('| 项目 | 金额（元） |\n| --- | ---: |\n'
                    '| 测试项目甲 | 100.00 |\n| 测试项目乙 | 200.00 |\n\n'
                    '说明：以上为虚构模拟数据，仅用于表格显示走查。')
        if 'ground' in name:
            text = ('<|ref|>title<|/ref|><|det|>[[75,40,900,90]]<|/det|>\n# 模拟材料标题\n\n'
                    '<|ref|>text<|/ref|><|det|>[[75,140,900,320]]<|/det|>\n'
                    '这是一段虚构的模拟正文，用于验证按模型坐标定位。\n\n'
                    '<|ref|>table<|/ref|><|det|>[[75,380,900,650]]<|/det|>\n'
                    '| 项目 | 金额（元） |\n| --- | ---: |\n'
                    '| 测试项目甲 | 100.00 |\n| 测试项目乙 | 200.00 |\n\n'
                    '<|ref|>image<|/ref|><|det|>[[75,750,900,900]]<|/det|>\n')
        return ('' if 'blank' in name else text, 'length' if 'long' in name else 'stop', None)
    if not config.api_url:
        raise ServiceError('NOT_CONFIGURED', '尚未配置模型接口地址', 503)
    payload = dict(model=config.model, max_tokens=config.max_tokens, stream=False,
                   messages=[dict(role='user', content=[
                       dict(type='image_url', image_url=dict(url=data['image'])),
                       dict(type='text', text=config.prompt)])])
    headers = {'Content-Type': 'application/json'}
    image = data['image']  # 版面分析误转正时要不转正重识别，先留住页图
    if protocol == 'paddlex_layout':
        # 契约修订 23：版面分析服务只收页图和开关，不发提示词、温度和附加参数。
        payload = layout_client.request_body(data, getattr(config, 'layout_orientation', False) is True,
                                             getattr(config, 'layout_seal', True) is not False,
                                             getattr(config, 'layout_image_ocr', True) is not False)
        if config.api_key:
            headers['Authorization'] = 'Bearer ' + config.api_key
    elif protocol == 'anthropic':
        mime, encoded = data['image'].split(';base64,', 1)
        payload.pop('stream')
        payload['messages'][0]['content'][0] = dict(type='image', source=dict(
            type='base64', media_type=mime[5:], data=encoded))
        headers['anthropic-version'] = '2023-06-01'
        if config.api_key:
            headers['x-api-key'] = config.api_key
    elif config.api_key:
        headers['Authorization'] = 'Bearer ' + config.api_key
    temperature = getattr(config, 'temperature', 0)
    if temperature is not None and protocol != 'paddlex_layout':
        payload['temperature'] = temperature
    for key, value in getattr(config, 'extra_body', {}).items():
        if value is None:
            payload.pop(key, None)
        elif key != 'file':
            payload[key] = value
    # Header names are case insensitive, including custom overrides.
    headers = {key.lower(): value for key, value in headers.items()}
    headers.update({key.lower(): value for key, value in getattr(config, 'extra_headers', {}).items()})
    for key, value in list(headers.items()):
        try:
            value.encode('latin-1')
        except UnicodeEncodeError:
            headers[key] = value.encode('utf-8')
    request = Request(config.api_url, data=json.dumps(payload).encode('utf-8'), headers=headers)
    del payload
    data.pop('image', None)
    opener = build_opener(NoRedirect())
    for attempt in range(config.upstream_retries + 1):
        response_received = False
        try:
            with opener.open(request, timeout=config.timeout_seconds) as response:
                response_received = True
                body = response.read()
            break
        except HTTPError as exc:
            # 限流与服务端错误按指数退避重试（1、2、4 秒，最长 8 秒），服务给了 Retry-After 时按它等待（最长 30 秒）。
            # 2026-12-03 500 页实测：网关满载时偶发 5xx/429，原先只重试 502–504 且固定等 1 秒，约 2% 页失败。
            LOG.warning('upstream http %s attempt %s/%s', exc.code, attempt + 1, config.upstream_retries + 1)
            if exc.code == 500 and protocol == 'paddlex_layout' and getattr(config, 'layout_orientation', False) is True:
                # 服务端未开方向分类时带 useDocOrientationClassify 会报 500：直接改用不转正识别，
                # 自动转正默认开也不会让这类服务整页失败（不转正那次仍按常规重试）。
                exc.close()
                LOG.warning('layout orientation request failed with 500, retrying without orientation')
                retry = copy.copy(config)
                retry.layout_orientation = False
                return recognize(dict(data, image=image), size, retry, False)
            if exc.code in RETRY_STATUSES and attempt < config.upstream_retries:
                delay = _retry_after(exc)
                exc.close()
                time.sleep(delay if delay is not None else min(8, 2 ** attempt))
                continue
            try:
                with exc:
                    error_body = exc.read(65536)
            except http.client.HTTPException as read_error:
                raise ServiceError('UPSTREAM_BAD_RESPONSE', '模型响应不完整', 502, True) from read_error
            error = ServiceError('UPSTREAM_HTTP', '识别失败，请重试或联系管理员',
                                 502, exc.code >= 500 or exc.code == 429)
            # Private diagnostics consumed only by the administrator probe.
            error.http_status, error.upstream_body = exc.code, error_body
            raise error from None
        except http.client.HTTPException as exc:
            raise ServiceError('UPSTREAM_BAD_RESPONSE', '模型响应不完整', 502, True) from exc
        except (socket.timeout, TimeoutError) as exc:
            raise ServiceError('UPSTREAM_TIMEOUT', '模型服务在配置时限内未返回结果', 504, True) from exc
        except (URLError, OSError) as exc:
            if isinstance(getattr(exc, 'reason', None), (socket.timeout, TimeoutError)):
                raise ServiceError('UPSTREAM_TIMEOUT', '模型服务在配置时限内未返回结果', 504, True) from exc
            reason = getattr(exc, 'reason', exc)
            if (not response_received and isinstance(reason, (ConnectionRefusedError, socket.gaierror))
                    and attempt < config.upstream_retries):
                time.sleep(1)
                continue
            raise ServiceError('UPSTREAM_UNREACHABLE', '无法连接模型服务', 502, True) from exc
    try:
        result = json.loads(body)
        if protocol == 'paddlex_layout':
            if result.get('errorCode') not in (0, None):
                raise ValueError('layout service error')
            flags, stats = [], {}
            text = layout_client.to_grounded(result['result'], flags, layout_client.skip_labels(config),
                                             qr_boxes=data.get('_qr_boxes'), stats=stats)
            confidence = layout_client.det_confidence(result['result'])
            probe = getattr(config, 'layout_probe', None)
            if isinstance(probe, list):
                probe.append(confidence)
            # 方向分类偶尔把正立页误判为倒置，转后输出乱码。转正过的页再不转正识别一次，
            # 不转正那次的版面检测置信度明显更高时用那次的结果。
            angle = layout_client.rotated_angle(result['result'])
            if getattr(config, 'layout_orientation', False) is True and angle:
                retry = copy.copy(config)
                retry.layout_orientation, retry.layout_probe = False, []
                try:
                    plain = recognize(dict(data, image=image), size, retry, False)
                except ServiceError:
                    plain = None  # 复核失败不影响已得到的转正结果
                if plain is not None and retry.layout_probe[0] - confidence > layout_client.ORIENTATION_MARGIN:
                    LOG.warning('layout page rotated %s rejected: confidence %.2f vs %.2f unrotated',
                                angle, confidence, retry.layout_probe[0])
                    return plain
            # 契约修订 25：压缩过重复循环的页记 repetition，队列据此标为「可能截断」。
            # 契约修订 30：转正角度随用量返回，供局部复核把裁图转正。
            extra = {'angle': angle} if angle else None
            if 'repetition' in flags:
                return text, 'repetition', extra
            if 'table_sparse' in flags:
                return text, 'table_sparse', dict(stats, **(extra or {}))
            return text, 'stop', extra
        if protocol == 'anthropic':
            text = result['content']
            finish = 'length' if result.get('stop_reason') == 'max_tokens' else 'stop'
            usage = result.get('usage')
            usage = dict(prompt_tokens=usage.get('input_tokens', 0), completion_tokens=usage.get('output_tokens', 0)) if isinstance(usage, dict) else None
        else:
            choice = result['choices'][0]
            text = choice['message']['content']
            finish = choice.get('finish_reason')
            usage = result.get('usage')
            usage = ({key: usage.get(key, 0) for key in ('prompt_tokens', 'completion_tokens')}
                     if isinstance(usage, dict) else None)
        if isinstance(text, list):
            text = ''.join(part['text'] for part in text if part.get('type') == 'text')
        if not isinstance(text, str):
            raise ValueError('content must be str')
        return text, finish, usage
    except (ValueError, UnicodeError, KeyError, IndexError, TypeError, AttributeError) as exc:
        raise ServiceError('UPSTREAM_BAD_RESPONSE', '模型返回结果格式无效', 502, True) from exc
