"""Validated settings overlay; the database RLock defines the lock order."""
import json
from types import SimpleNamespace
from urllib.parse import urlsplit

if __package__:
    from .config import DEFAULTS, CLASSIFY_LIMITS, MAX_CONCURRENCY
    from .ocr_client import ServiceError
    from . import audit
else:
    from config import DEFAULTS, CLASSIFY_LIMITS, MAX_CONCURRENCY
    from ocr_client import ServiceError
    import audit


def spec(group, label, kind, low=None, high=None, unit=None):
    item = dict(group=group, label=label, type=kind)
    if low is not None:
        item.update(min=low, max=high)
    if unit:
        item['unit'] = unit
    return item


SPECS = {
    # Hidden per-builtin-model overrides. They are persisted like settings but
    # intentionally omitted from the runtime-parameters page.
    'builtin_timeout_seconds': spec('model', '内置模型超时', 'integer', 10, 1800, '秒'),
    'builtin_max_concurrency': spec('model', '内置模型并发', 'integer', 1, MAX_CONCURRENCY),
    'classify_enabled': spec('classify', '启用智能识别', 'boolean'),
    'classify_model_id': spec('classify', '分类模型 ID（-1 跟随当前模型）', 'integer',
                              *CLASSIFY_LIMITS['classify_model_id']),
    'classify_threshold': spec('classify', '自动路由阈值', 'integer',
                               *CLASSIFY_LIMITS['classify_threshold'], unit='%'),
    'classify_option_min': spec('classify', '候选最低概率', 'integer',
                                *CLASSIFY_LIMITS['classify_option_min'], unit='%'),
    'classify_timeout': spec('classify', '分类请求超时', 'integer',
                             *CLASSIFY_LIMITS['classify_timeout'], unit='秒'),
    'classify_await_minutes': spec('classify', '待确认时限（超时归入「其他材料」识别；0 表示一直等待）', 'integer',
                                   *CLASSIFY_LIMITS['classify_await_minutes'], unit='分钟'),
    'layout_model_id': spec('model', '复杂版面服务 ID（-1 未启用）', 'integer',
                            *CLASSIFY_LIMITS['layout_model_id']),
    'loop_fallback_model_id': spec('model', '重复循环时改用的备用模型 ID（-1 不启用）', 'integer',
                                   *CLASSIFY_LIMITS['loop_fallback_model_id']),
    'statement_check': spec('model', '银行流水自动核验余额与笔数', 'boolean'),
    'financial_check': spec('model', '自动核验财务报表勾稽关系和各类表格的合计', 'boolean'),
    'recheck_model_id': spec('model', '财务报表勾稽不符或银行流水余额断开时局部复核模型 ID（-1 不启用）', 'integer',
                             *CLASSIFY_LIMITS['recheck_model_id']),
    'table_retry_limit': spec('model', '表格缺失时增强图重识别次数（0 不重试）', 'integer',
                              *CLASSIFY_LIMITS['table_retry_limit']),
    'band_retry_depth': spec('model', '输出过长或循环时分条带重识别，失败条带再对半切的层数（0 不分条带）',
                             'integer', *CLASSIFY_LIMITS['band_retry_depth']),
    'layout_fallback': spec('model', '版面分析失败时改用常规识别', 'boolean'),
    'layout_seal': spec('model', '版面分析识别印章文字', 'boolean'),
    'layout_image_ocr': spec('model', '版面分析识别图片中的文字', 'boolean'),
    'layout_keep_header': spec('model', '版面分析保留页眉', 'boolean'),
    'layout_keep_footer': spec('model', '版面分析保留页脚', 'boolean'),
    'layout_keep_number': spec('model', '版面分析保留页码', 'boolean'),
    'layout_orientation': spec('model', '版面分析自动转正横躺、倒置的页（服务端未开方向分类时自动按不转正识别）', 'boolean'),
    'api_url': spec('model', '模型接口地址', 'string', 0, 500),
    'model': spec('model', '模型名称', 'string', 1, 100),
    'api_key': spec('model', '模型密钥', 'string', 0, 16384),
    'prompt': spec('model', '提示词', 'string', 1, 2000),
    'max_tokens': spec('model', '输出上限', 'integer', 16, 65536),
    'timeout_seconds': spec('model', '模型超时', 'integer', 10, 1800, '秒'),
    'upstream_retries': spec('model', '重试次数', 'integer', 0, 5),
    'max_concurrency': spec('model', '页识别并发', 'integer', 1, MAX_CONCURRENCY),
    'max_region_concurrency': spec('model', '局部识别并发', 'integer', 1, 8),
    'pdf_long_edge': spec('image', 'PDF页图长边', 'integer', 1000, 4000, '像素'),
    'pdf_split_concurrency': spec('image', 'PDF 同时拆分数', 'integer', 1, 4),
    'image_long_edge': spec('image', '图片长边', 'integer', 1000, 4096, '像素'),
    'max_image_bytes': spec('image', '单页图片上限', 'integer', 1048576, 50 * 1048576, '字节'),
    'max_file_bytes': spec('image', '文件大小上限', 'integer', 1048576, 500 * 1048576, '字节'),
    'max_pages': spec('image', '材料页数上限', 'integer', 1, 2000),
    'max_documents_per_batch': spec('quota', '每人每日材料数上限', 'integer', 1, 5000),
    'max_pages_per_batch': spec('quota', '每人每日页数上限', 'integer', 1, 50000),
    'export_merge_limit': spec('quota', '每次合并导出材料数上限', 'integer', *CLASSIFY_LIMITS['export_merge_limit'], '份'),
    'min_free_disk_mb': spec('quota', '最小可用磁盘空间', 'integer', 100, 1048576, 'MiB'),
    'image_retention_days': spec('account', '原件保留天数', 'integer', 1, 3650, '天'),
    'session_idle_minutes': spec('account', '会话空闲时限', 'integer', 5, 480, '分钟'),
    'password_min_length': spec('account', '密码最小长度', 'integer', 6, 64),
    'password_require_mix': spec('account', '密码同时包含字母与数字', 'boolean'),
}


def invalid(key):
    raise ServiceError('BAD_REQUEST', '设置项无效或被环境变量锁定', 400, details={'key': key})


def validate(key, value):
    if key not in SPECS:
        invalid(key)
    meta = SPECS[key]
    kind = meta['type']
    if key in ('builtin_timeout_seconds', 'builtin_max_concurrency') and value is None:
        return value
    if type(value) is not {'string': str, 'integer': int, 'boolean': bool}[kind]:
        invalid(key)
    size = len(value) if kind == 'string' else value
    if 'min' in meta and not meta['min'] <= size <= meta['max']:
        invalid(key)
    if key == 'api_url' and value:
        try:
            parts = urlsplit(value)
            if (parts.scheme not in ('http', 'https') or not parts.hostname or parts.fragment
                    or parts.username is not None or parts.password is not None
                    or any(c.isspace() or ord(c) < 32 for c in value)):
                invalid(key)
            parts.port
        except ValueError:
            invalid(key)
    if key == 'api_key' and any(ord(c) < 32 or ord(c) == 127 for c in value):
        invalid(key)
    return value


class RuntimeSettings:
    def __init__(self, db, config):
        self.db, self.base = db, config
        self._stamp, self._saved = None, {}

    def _read(self):
        # Detect committed settings writes, including separate maintenance processes.
        row = self.db.one("SELECT value FROM settings WHERE `key`='_rev'")
        stamp = int(row['value']) if row else 0
        if stamp != self._stamp or self.db._depth:
            saved = {}
            for row in self.db.query('SELECT `key`,value FROM settings'):
                key = row['key']
                if key not in SPECS:
                    continue
                try:
                    value = json.loads(row['value'])
                except ValueError:
                    value = row['value']
                saved[key] = validate(key, value)
            self._saved, self._stamp = saved, None if self.db._depth else stamp
        return self._saved

    def _value(self, key, saved):
        if key in getattr(self.base, '_env_keys', ()):
            return getattr(self.base, key), 'env'
        if key in saved:
            return saved[key], 'ui'
        default = getattr(self.base, key, None if key.startswith('builtin_') else DEFAULTS[key])
        value = getattr(self.base, key, default)
        source = 'file' if key in getattr(self.base, '_file_keys', ()) or value != default else 'default'
        return value, source

    def __getattr__(self, key):
        if key not in SPECS:
            return getattr(self.base, key)
        with self.db.lock:
            return self._value(key, self._read())[0]

    def snapshot(self, profile=None):
        with self.db.lock:
            if __package__:
                from .model_profiles import ModelProfiles
            else:
                from model_profiles import ModelProfiles
            saved = self._read()
            values = {key: getattr(self.base, key, default) for key, default in DEFAULTS.items()}
            values.update({key: self._value(key, saved)[0] for key in SPECS})
            return SimpleNamespace(**ModelProfiles(self).overlay(values, profile))

    def items(self):
        with self.db.lock:
            saved = self._read()
            result = []
            for key, meta in SPECS.items():
                if key.startswith('builtin_'):
                    continue
                value, source = self._value(key, saved)
                item = dict(meta, key=key, value=value, default=DEFAULTS[key],
                            source=source, editable=source != 'env')
                if key == 'api_key':
                    item.update(value=None, default=None, configured=bool(value))
                result.append(item)
            return result

    def _validate_update(self, values, reset):
        if not isinstance(values, dict) or not isinstance(reset, (list, tuple)):
            invalid('values' if not isinstance(values, dict) else 'reset')
        for key in list(values) + list(reset):
            if not isinstance(key, str) or key not in SPECS:
                invalid(key if isinstance(key, str) else 'reset')
            if key in getattr(self.base, '_env_keys', ()) or key in values and key in reset:
                invalid(key)
        for key, value in values.items():
            validate(key, value)
            if (key == 'classify_model_id' and value > 0 and not self.db.one(
                    "SELECT id FROM model_profiles WHERE id=? AND protocol<>'paddlex_layout'", (value,))):
                invalid(key)
            if (key == 'layout_model_id' and value != -1 and not self.db.one(
                    "SELECT id FROM model_profiles WHERE id=? AND protocol='paddlex_layout'", (value,))):
                invalid(key)

    def preview(self, values):
        with self.db.lock:
            self._validate_update(values, ())
            result = self.snapshot()
            for key, value in values.items():
                setattr(result, key, value)
            return result

    def update(self, values, reset=(), actor=None, ip=''):
        with self.db.transaction():
            self._validate_update(values, reset)
            saved = self._read()
            changes = []
            for key in list(values) + list(dict.fromkeys(reset)):
                old = self._value(key, saved)[0]
                new = values[key] if key in values else getattr(self.base, key, None if key.startswith('builtin_') else DEFAULTS[key])
                changes.append(dict(key=key, old='***' if key == 'api_key' else old,
                                    new='***' if key == 'api_key' else new))
            for key, value in values.items():
                self.db.upsert('settings', ('key', 'value'),
                                (key, json.dumps(value, ensure_ascii=False)), ('key',))
            for key in reset:
                self.db.execute('DELETE FROM settings WHERE `key`=?', (key,))
            self.db.bump_settings_revision()
            audit.write(self.db, 'settings_update', actor, ip,
                        detail={'changes': changes, 'reset': list(reset)})
            self._stamp = None
