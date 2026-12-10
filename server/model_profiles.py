"""Validated model registry; secret values never enter public DTOs or audit details."""
import ipaddress
import json
import math
import re
from urllib.parse import urlsplit

if __package__:
    from .db import now, IntegrityError
    from .config import MAX_CONCURRENCY
    from .ocr_client import ServiceError
    from . import audit
else:
    from db import now, IntegrityError
    from config import MAX_CONCURRENCY
    from ocr_client import ServiceError
    import audit


# 通用视觉模型易把段落「整理」成表格或省略重复段（2026-11-22 实测 GLM-4V-Flash 漏字 65%→0.1%），须明确要求逐字转写。
DEFAULT_PROMPT = ('逐字转写图片中的全部文字，保持原文的段落、顺序和用词，不要总结、不要改写、不要合并或省略重复内容，'
                  '不要把段落整理成表格；只有原图本身是表格时才输出 Markdown 表格。不要添加任何解释。')
FIELDS = {'name', 'protocol', 'base_url', 'model', 'api_key', 'prompt', 'max_tokens',
          'temperature', 'extra_headers', 'extra_body', 'timeout_seconds', 'max_concurrency'}
BUILTIN = {'base_url': 'api_url', 'api_key': 'api_key', 'model': 'model',
           'prompt': 'prompt', 'max_tokens': 'max_tokens',
           'timeout_seconds': 'builtin_timeout_seconds', 'max_concurrency': 'builtin_max_concurrency'}


def invalid(field):
    raise ServiceError('BAD_REQUEST', '模型配置字段无效或被环境变量锁定', 400,
                       details={'field': field})


def endpoint(protocol, base_url):
    value = base_url.rstrip('/')
    if protocol == 'openai':
        return value if value.endswith('/chat/completions') else value + '/chat/completions'
    if protocol == 'paddlex_layout':
        return value if value.endswith('/layout-parsing') else value + '/layout-parsing'
    if value.endswith('/messages'):
        return value
    return value + ('/messages' if value.endswith('/v1') else '/v1/messages')


def external(url):
    host = (urlsplit(url).hostname or '').lower()
    if not host:
        return False
    try:
        address = ipaddress.ip_address(host)
        return not (address.is_loopback or address.is_private or address.is_link_local)
    except ValueError:
        return not (host == 'localhost' or '.' not in host
                    or host.endswith(('.local', '.internal', '.lan')))


def validate(values, builtin=False):
    if not isinstance(values, dict):
        invalid('values')
    for field, value in values.items():
        if field not in (BUILTIN if builtin else FIELDS):
            invalid(field)
        if field in ('name', 'model', 'prompt', 'base_url', 'api_key'):
            limits = {'name': (1, 50), 'model': (1, 100), 'prompt': (1, 2000),
                      'base_url': (0 if builtin else 1, 500), 'api_key': (0, 16384)}
            low, high = limits[field]
            if not isinstance(value, str) or not low <= len(value) <= high or (low and not value.strip()):
                invalid(field)
        if field == 'base_url' and value:
            try:
                parts = urlsplit(value)
                if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.fragment
                        or parts.username is not None or parts.password is not None
                        or any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in value)):
                    invalid(field)
                parts.port
            except ValueError:
                invalid(field)
        if field == 'api_key' and any(ord(c) < 32 or ord(c) == 127 for c in value):
            invalid(field)
        if field == 'protocol' and value not in ('openai', 'anthropic', 'paddlex_layout'):
            invalid(field)
        if field == 'max_tokens' and (type(value) is not int or not 16 <= value <= 65536):
            invalid(field)
        if field in ('timeout_seconds', 'max_concurrency') and value is not None:
            low, high = (10, 1800) if field == 'timeout_seconds' else (1, MAX_CONCURRENCY)
            if type(value) is not int or not low <= value <= high:
                invalid(field)
        if field == 'temperature' and value is not None:
            if type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 2:
                invalid(field)
        if field == 'extra_headers':
            if not isinstance(value, dict) or len(value) > 20:
                invalid(field)
            for key, header in value.items():
                if (not isinstance(key, str) or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", key)
                        or key.lower() in ('host', 'content-length', 'transfer-encoding', 'connection')
                        or not isinstance(header, str) or len(header) > 4096
                        or any(ord(c) < 32 or ord(c) == 127 for c in header)):
                    invalid(field)
        if field == 'extra_body':
            if not isinstance(value, dict) or 'messages' in value:
                invalid(field)
            try:
                if len(json.dumps(value, ensure_ascii=False, allow_nan=False).encode('utf-8')) > 8192:
                    invalid(field)
            except (ValueError, TypeError, UnicodeError):
                invalid(field)
    return values


class ModelProfiles:
    def __init__(self, settings):
        self.settings, self.db = settings, settings.db

    def active_id(self):
        row = self.db.one("SELECT value FROM settings WHERE `key`='active_model_id'")
        return int(row['value']) if row else 0

    def get(self, model_id):
        if type(model_id) is not int or model_id < 0:
            invalid('id')
        if model_id == 0:
            saved = self.settings._read()
            values = {field: self.settings._value(key, saved)[0] for field, key in BUILTIN.items()}
            return dict(values, id=0, name='默认模型', protocol='openai', temperature=0,
                        extra_headers={}, extra_body={}, updated_at=None)
        row = self.db.one('SELECT * FROM model_profiles WHERE id=?', (model_id,))
        if not row:
            raise ServiceError('NOT_FOUND', '模型不存在', 404)
        row['extra_headers'] = json.loads(row.pop('extra_headers_json'))
        row['extra_body'] = json.loads(row.pop('extra_body_json'))
        return row

    def public(self, row):
        result = {key: row[key] for key in ('id', 'name', 'protocol', 'base_url', 'model', 'prompt',
                                            'max_tokens', 'temperature', 'extra_body', 'timeout_seconds',
                                            'max_concurrency', 'updated_at')}
        result.update(builtin=row['id'] == 0, endpoint=self.endpoint(row),
                      extra_header_names=list(row['extra_headers']), key_configured=bool(row['api_key']),
                      locked=[field for field, key in BUILTIN.items()
                              if key in getattr(self.settings.base, '_env_keys', ())] if row['id'] == 0 else [],
                      external=external(row['base_url']), active=row['id'] == self.active_id())
        return result

    @staticmethod
    def endpoint(row):
        return row['base_url'] if row['id'] == 0 else endpoint(row['protocol'], row['base_url'])

    def overlay(self, values, row=None):
        row = row if row is not None else self.get(self.active_id())
        values.update({key: row[key] for key in ('protocol', 'api_key', 'model', 'prompt', 'max_tokens',
                                                'temperature', 'extra_headers', 'extra_body')})
        # 契约修订 22：模型自己的超时覆盖全局值；并发上限由识别队列按模型计数（空表示只受全局上限约束）。
        if row.get('timeout_seconds') is not None:
            values['timeout_seconds'] = row['timeout_seconds']
        values['model_concurrency'] = row.get('max_concurrency')
        values.update(api_url=self.endpoint(row), endpoint=self.endpoint(row), active_model_id=row['id'],
                      model_name=row['name'], external=external(row['base_url']),
                      model_label='模拟模式' if values['mock'] else row['name'] + ' · ' + row['model'])
        return values

    def layout_setting(self):
        """(layout_model_id, locked): -1 means complex-layout mode is not configured."""
        with self.db.lock:
            value, source = self.settings._value('layout_model_id', self.settings._read())
        return value, source == 'env'

    def classify_setting(self):
        """(classify_model_id, locked): -1 follows the active recognition model."""
        with self.db.lock:
            value, source = self.settings._value('classify_model_id', self.settings._read())
        return value, source == 'env'

    def listing(self):
        # 契约修订 21：分类模型在模型配置页单独指定，列表标出实际用于分类的模型。
        classify_id, locked = self.classify_setting()
        active_id = self.active_id()
        used = active_id if classify_id == -1 else classify_id
        layout_id, layout_locked = self.layout_setting()
        items = [self.public(self.get(i)) for i in
                 [0] + [r['id'] for r in self.db.query('SELECT id FROM model_profiles ORDER BY id')]]
        for item in items:
            item['classify'] = item['id'] == used
            item['layout'] = item['id'] == layout_id
        return dict(ok=True, active_id=active_id, classify_model_id=classify_id, classify_locked=locked,
                    layout_model_id=layout_id, layout_locked=layout_locked, items=items)

    def save(self, values, model_id=None, actor=None, ip=''):
        validate(values, model_id == 0)
        with self.db.transaction():
            if model_id == 0:
                mapped = {BUILTIN[k]: v for k, v in values.items()}
                try:
                    self.settings.update(mapped, actor=actor, ip=ip)
                except ServiceError as exc:
                    invalid(next((k for k, v in BUILTIN.items() if v == (exc.details or {}).get('key')), 'values'))
                row = self.get(0)
            else:
                row = self.get(model_id) if model_id is not None else dict(
                    api_key='', prompt=DEFAULT_PROMPT, max_tokens=4096, temperature=0,
                    timeout_seconds=None, max_concurrency=None, extra_headers={}, extra_body={})
                row.update(values)
                for field in ('name', 'protocol', 'base_url', 'model'):
                    if field not in row:
                        invalid(field)
                if model_id is not None and 'protocol' in values:
                    # 在用的模型不能改成另一类用途的协议（契约修订 23）。
                    layout = row['protocol'] == 'paddlex_layout'
                    if layout and (self.active_id() == model_id or self.classify_setting()[0] == model_id):
                        invalid('protocol')
                    if not layout and self.layout_setting()[0] == model_id:
                        invalid('protocol')
                row['updated_at'] = now()
                fields = ('name', 'protocol', 'base_url', 'api_key', 'model', 'prompt', 'max_tokens',
                          'temperature', 'extra_headers_json', 'extra_body_json', 'timeout_seconds',
                          'max_concurrency', 'updated_at')
                args = [json.dumps(row[k[:-5]], ensure_ascii=False) if k.endswith('_json') else row[k] for k in fields]
                try:
                    if model_id is None:
                        result = self.db.execute('INSERT INTO model_profiles(' + ','.join(fields) + ',created_at) VALUES('
                                                 + ','.join('?' for _ in fields) + ',?)', args + [now()])
                        row['id'] = result.lastrowid
                    else:
                        self.db.execute('UPDATE model_profiles SET ' + ','.join(k + '=?' for k in fields)
                                        + ' WHERE id=?', args + [model_id])
                except IntegrityError:
                    raise ServiceError('DUPLICATE_NAME', '模型名称已存在', 409)
            audit.write(self.db, 'model_create' if model_id is None else 'model_update', actor, ip,
                        detail=dict(id=row['id'], name=row['name'], fields=sorted(values)))
            return dict(ok=True, model=self.public(row))

    def activate(self, model_id, actor=None, ip=''):
        with self.db.transaction():
            row = self.get(model_id)
            if row['protocol'] == 'paddlex_layout':
                # 版面分析服务只能用于复杂版面，不能作识别用模型。
                invalid('id')
            self.db.upsert('settings', ('key', 'value'), ('active_model_id', str(model_id)), ('key',))
            self.db.bump_settings_revision()
            audit.write(self.db, 'model_activate', actor, ip, detail=dict(id=model_id, name=row['name']))
        return dict(ok=True, active_id=model_id)

    def delete(self, model_id, actor=None, ip=''):
        with self.db.transaction():
            if model_id == 0:
                invalid('id')
            row = self.get(model_id)
            if self.active_id() == model_id:
                raise ServiceError('MODEL_IN_USE', '不能删除当前使用的模型', 409)
            if self.classify_setting()[0] == model_id:
                raise ServiceError('MODEL_IN_USE', '该模型正用于智能分类，请先更换分类模型', 409)
            if self.layout_setting()[0] == model_id:
                raise ServiceError('MODEL_IN_USE', '该服务正用于复杂版面，请先更换或停用', 409)
            self.db.execute('DELETE FROM model_profiles WHERE id=?', (model_id,))
            # Categories routed to the deleted model fall back to the active model.
            self.db.execute('UPDATE categories SET model_id=NULL WHERE model_id=?', (model_id,))
            audit.write(self.db, 'model_delete', actor, ip, detail=dict(id=model_id, name=row['name']))
        return dict(ok=True)

    def preview(self, model_id=None, values=None):
        values = {} if values is None else values
        validate(values, model_id == 0)
        with self.db.lock:
            row = self.get(model_id) if model_id is not None else dict(
                id=-1, name='连接测试', protocol='openai', api_key='', prompt=DEFAULT_PROMPT,
                max_tokens=4096, temperature=0, extra_headers={}, extra_body={})
            values = dict(values)
            if not values.get('api_key'):
                values.pop('api_key', None)
            row.update(values)
            for field in ('base_url', 'model'):
                if field not in row:
                    invalid(field)
            return self.settings.snapshot(profile=row)
