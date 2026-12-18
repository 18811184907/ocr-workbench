"""Material categories: admin-maintained names, descriptions and per-category model routing."""
import logging
import re

if __package__:
    from .db import now, IntegrityError
    from .ocr_client import ServiceError
    from .model_profiles import ModelProfiles
    from . import audit
else:
    from db import now, IntegrityError
    from ocr_client import ServiceError
    from model_profiles import ModelProfiles
    import audit

FIELDS = ('name', 'description', 'model_id', 'prompt', 'enabled', 'sort', 'layout_mode', 'code', 'layout_model_id', 'compare_model_id')
CODE_RE = re.compile(r'^[a-z][a-z0-9_-]{0,31}$')
LOG = logging.getLogger('ocr.categories')
OTHER_CODE = 'other'

# 契约修订 24：预置九类材料（初始建议，管理员可改）。只在首次启动时补建一次，不写死在识别流程里。
PRESETS = (
    ('certificate', '证照证件', '身份证、营业执照、户口本、银行卡、不动产权证、驾驶证等证件照片或扫描件。', True),
    ('bank_statement', '银行流水', '个人流水、企业流水、银行对账单、交易明细，通常是多页、带交易日期、摘要、收支和余额的表格。', True),
    ('voucher', '票据凭证', '发票、银行回单、支票、存单、汇票等单张票据。', True),
    ('financial_statement', '财务报表', '资产负债表、利润表、现金流量表、审计报告，含会计科目和金额表格。', True),
    ('contract', '合同协议', '借款、担保、采购、销售合同及授权协议，含条款编号、签章页。', True),
    ('trade_document', '贸易单据', '信用证、商业发票、报关单、提单、装箱单，常含外文和计量单位。', True),
    ('business_form', '业务表单', '开户申请表、贷款申请表、客户信息登记表等填写类表单，含勾选和手写内容。', True),
    ('general_document', '通用文档', '公文、制度、报告、会议纪要、企业年报等以正文为主的文档。', True),
    (OTHER_CODE, '其他材料', '无法归入上述类别的材料。', True),
)
BASE_PROMPT = ('逐字转写图片中的全部可辨识文字，忠实原文，保持数字、符号、顺序及字段关系，'
               '不改写、不总结、不推测、不补全；无法辨识的内容标记为[无法辨识]。')
SUGGESTED_PROMPTS = {
    'certificate': '重点：字段名与字段值一一对应，证件号码、日期逐位准确。',
    'bank_statement': '重点：交易日期、摘要、收入、支出、余额逐行对应，表格用 Markdown 表格保留行列。',
    'voucher': '重点：票据号码、金额（大小写）、日期及其他票据信息。',
    'financial_statement': '重点：会计科目、金额单位、期间、精度和正负号，表格用 Markdown 表格保留结构。',
    'contract': '重点：条款编号与原文完整，表格、签章和附注不遗漏。',
    'trade_document': '重点：多语言内容按原文保留，贸易字段、数字及计量单位准确。',
    'business_form': '重点：字段对应关系、勾选状态（用 ☑/☐ 表示）、手写内容。',
    'general_document': '重点：标题层级、正文顺序、内容完整。',
    OTHER_CODE: '重点：通用文字识别，保留原始内容和版式顺序。',
}
# 旧类别按名称归入预置类别（顺序即优先级：先判断更具体的词）。
MAPPING = (
    ('trade_document', ('信用证', '报关', '提单', '装箱', '商业发票', '贸易')),
    ('bank_statement', ('流水', '对账单', '交易明细')),
    ('financial_statement', ('报表', '资产负债', '利润表', '现金流量', '审计报告')),
    ('voucher', ('发票', '回单', '票据', '凭证', '支票', '存单', '汇票')),
    ('certificate', ('身份证', '证件', '证照', '营业执照', '户口', '驾驶证', '产权证', '银行卡')),
    ('contract', ('合同', '协议')),
    ('business_form', ('开户', '申请', '登记表', '表单')),
    ('general_document', ('公文', '制度', '报告', '纪要', '年报')),
)


def suggested_prompt(code):
    extra = SUGGESTED_PROMPTS.get(code)
    return BASE_PROMPT + extra if extra else ''


def map_name(name):
    for code, words in MAPPING:
        if any(word in name for word in words):
            return code
    return None


def invalid(field):
    raise ServiceError('BAD_REQUEST', '类别字段无效', 400, details={'field': field})


def validate(values, creating):
    if not isinstance(values, dict):
        invalid('values')
    for field in values:
        if field not in FIELDS:
            invalid(field)
    if creating and 'name' not in values:
        invalid('name')
    limits = {'name': (1, 50), 'description': (0, 2000), 'prompt': (0, 2000)}
    for field, (low, high) in limits.items():
        if field in values:
            value = values[field]
            if not isinstance(value, str) or not low <= len(value.strip()) <= high or len(value) > high:
                invalid(field)
            if any(ord(c) < 32 and c not in '\n\t' for c in value):
                invalid(field)
    if 'name' in values:
        values['name'] = values['name'].strip()
        if values['name'] in ('未分类', '智能识别'):
            invalid('name')
    if 'model_id' in values and values['model_id'] is not None and (
            type(values['model_id']) is not int or values['model_id'] < 0):
        invalid('model_id')
    if 'code' in values:
        code = values['code']
        if code == '':
            values['code'] = None
        elif not isinstance(code, str) or not CODE_RE.match(code.strip()):
            invalid('code')
        else:
            values['code'] = code.strip()
    if 'layout_model_id' in values and values['layout_model_id'] is not None and (
            type(values['layout_model_id']) is not int or values['layout_model_id'] < 1):
        invalid('layout_model_id')
    for field in ('enabled', 'layout_mode'):
        if field in values and type(values[field]) is not bool:
            invalid(field)
    if 'sort' in values and (type(values['sort']) is not int or not -100000 <= values['sort'] <= 100000):
        invalid('sort')
    return values


class Categories:
    def __init__(self, settings):
        # 测试中的静态配置没有 db/snapshot，route 直接返回原配置。
        self.settings, self.db = settings, getattr(settings, 'db', None)

    def get(self, category_id):
        row = self.db.one('SELECT * FROM categories WHERE id=?', (category_id,))
        if not row:
            raise ServiceError('NOT_FOUND', '类别不存在', 404)
        return row

    @staticmethod
    def public(row, names=None):
        result = {key: row[key] for key in ('id', 'name', 'description', 'model_id', 'prompt', 'sort', 'updated_at')}
        result['enabled'] = bool(row['enabled'])
        result['layout_mode'] = bool(row.get('layout_mode'))
        result['compare_model_id'] = row.get('compare_model_id')
        result['code'] = row.get('code')
        result['layout_model_id'] = row.get('layout_model_id')
        result['suggested_prompt'] = suggested_prompt(row.get('code'))
        if names is not None:
            result['model_name'] = names.get(row['model_id']) if row['model_id'] is not None else None
            result['layout_model_name'] = (names.get(row['layout_model_id'])
                                           if row.get('layout_model_id') is not None else None)
        return result

    def listing(self, enabled_only=False):
        rows = self.db.query('SELECT * FROM categories' + (' WHERE enabled=1' if enabled_only else '')
                             + ' ORDER BY sort,id')
        if enabled_only:
            return dict(ok=True, items=[dict({k: r[k] for k in ('id', 'name', 'description')}, code=r.get('code'),
                                             layout_mode=bool(r.get('layout_mode'))) for r in rows])
        names = {0: '默认模型'}
        names.update({r['id']: r['name'] for r in self.db.query('SELECT id,name FROM model_profiles')})
        return dict(ok=True, items=[self.public(r, names) for r in rows])

    def save(self, values, category_id=None, actor=None, ip=''):
        validate(values, category_id is None)
        with self.db.transaction():
            if values.get('model_id') is not None:
                if ModelProfiles(self.settings).get(values['model_id'])['protocol'] == 'paddlex_layout':
                    invalid('model_id')
            compare = values.get('compare_model_id')
            if compare is not None:
                if type(compare) is not int or not 0 <= compare <= 2147483647:
                    invalid('compare_model_id')
                try:
                    profile = ModelProfiles(self.settings).get(compare)
                except ServiceError:
                    invalid('compare_model_id')
                if profile['protocol'] == 'paddlex_layout':
                    invalid('compare_model_id')
            if values.get('layout_model_id') is not None:
                try:
                    protocol = ModelProfiles(self.settings).get(values['layout_model_id'])['protocol']
                except ServiceError:
                    protocol = None
                if protocol != 'paddlex_layout':
                    invalid('layout_model_id')
            row = self.get(category_id) if category_id is not None else dict(
                description='', model_id=None, prompt='', enabled=1, sort=0, layout_mode=0, code=None,
                layout_model_id=None, compare_model_id=None)
            row.update(values)
            row['enabled'] = 1 if row['enabled'] else 0
            row['layout_mode'] = 1 if row.get('layout_mode') else 0
            row['updated_at'] = now()
            fields = FIELDS + ('updated_at',)
            args = [row[k] for k in fields]
            try:
                if category_id is None:
                    result = self.db.execute('INSERT INTO categories(' + ','.join(fields) + ',created_at) VALUES('
                                             + ','.join('?' for _ in fields) + ',?)', args + [now()])
                    row['id'] = result.lastrowid
                else:
                    self.db.execute('UPDATE categories SET ' + ','.join(k + '=?' for k in fields) + ' WHERE id=?',
                                    args + [category_id])
            except IntegrityError:
                if row.get('code') and self.db.one('SELECT id FROM categories WHERE code=? AND id<>?',
                                                   (row['code'], row.get('id') or 0)):
                    raise ServiceError('DUPLICATE_CODE', '类别编码已存在', 409, details={'field': 'code'})
                raise ServiceError('DUPLICATE_NAME', '类别名称已存在', 409)
            audit.write(self.db, 'category_create' if category_id is None else 'category_update', actor, ip,
                        detail=dict(id=row['id'], name=row['name'], fields=sorted(values)))
            return dict(ok=True, category=self.public(self.get(row['id'])))

    def delete(self, category_id, actor=None, ip=''):
        with self.db.transaction():
            row = self.get(category_id)
            self.db.execute('DELETE FROM categories WHERE id=?', (category_id,))
            audit.write(self.db, 'category_delete', actor, ip, detail=dict(id=category_id, name=row['name']))
        return dict(ok=True)

    def seed_presets(self):
        """首次启动补建预置九类；同名类别补上编码，其余旧类别按名称能归入预置类别的停用。只执行一次。"""
        with self.db.transaction():
            if self.db.one("SELECT value FROM settings WHERE `key`='category_presets'"):
                return None
            existing = self.db.query('SELECT * FROM categories')
            by_name = {row['name']: row for row in existing}
            used = {row['code'] for row in existing if row.get('code')}
            names = {name for _, name, _, _ in PRESETS}
            created = []
            stamp = now()
            for index, (code, name, description, layout) in enumerate(PRESETS):
                row = by_name.get(name)
                if row:
                    if not row.get('code') and code not in used:
                        self.db.execute('UPDATE categories SET code=? WHERE id=?', (code, row['id']))
                        used.add(code)
                    self.db.execute('UPDATE categories SET sort=? WHERE id=?', (index + 1, row['id']))
                    continue
                if code in used:
                    continue
                self.db.execute('INSERT INTO categories(name,description,model_id,prompt,enabled,sort,layout_mode,code,'
                                'layout_model_id,created_at,updated_at) VALUES(?,?,NULL,\'\',1,?,?,?,NULL,?,?)',
                                (name, description, index + 1, 1 if layout else 0, code, stamp, stamp))
                used.add(code)
                created.append(name)
            mapped = []
            # 排序：预置九类在前，仍启用的自建类别其次，停用的排最后，各自保持原相对顺序。
            for row in existing:
                if row['name'] in names:
                    continue
                code = map_name(row['name']) if row['enabled'] else None
                if code:
                    target = next(name for preset, name, _, _ in PRESETS if preset == code)
                    mapped.append(dict(name=row['name'], to=target))
                enabled = row['enabled'] and not code
                sort = min(100000, (100 if enabled else 1000) + (row['sort'] or 0))
                self.db.execute('UPDATE categories SET enabled=?,sort=?,updated_at=? WHERE id=?',
                                (1 if enabled else 0, sort, stamp, row['id']))
            self.db.upsert('settings', ('key', 'value'), ('category_presets', '1'), ('key',))
            audit.write(self.db, 'category_presets', None, '', detail=dict(created=created, mapped=mapped))
        if mapped:
            LOG.warning('category presets: disabled old categories %s', mapped)
        return dict(created=created, mapped=mapped)

    def fallback_name(self):
        """分类失败时的去向：启用的「其他材料」（编码 other），没有时为未分类。"""
        row = self.db.one('SELECT name FROM categories WHERE code=? AND enabled=1', (OTHER_CODE,))
        return row['name'] if row else '未分类'

    def strategy(self, category, layout=None):
        """契约修订 24：材料取得类别时固定的识别策略。之后改类别配置只影响新任务。"""
        if not hasattr(self.settings, 'snapshot'):
            return None
        with self.db.lock:
            row = self.db.one('SELECT * FROM categories WHERE name=? AND enabled=1', (category,)) \
                if isinstance(category, str) else None
            model_id = row['model_id'] if row and row['model_id'] is not None else ModelProfiles(self.settings).active_id()
            on = bool(row and row.get('layout_mode')) if layout is None else bool(layout)
            layout_id = -1
            if on:
                layout_id = row['layout_model_id'] if row and row.get('layout_model_id') is not None \
                    else getattr(self.settings, 'layout_model_id', -1)
            return dict(category=category, code=row.get('code') if row else None, model_id=model_id,
                        compare_model_id=row.get('compare_model_id') if row else None,
                        prompt=row['prompt'] if row else '', layout=on, layout_model_id=layout_id)

    def route_strategy(self, strategy):
        """按材料固定的策略生成调用配置。所选模型已删除时明确报错，不换用其他模型。"""
        with self.db.lock:
            try:
                profile = ModelProfiles(self.settings).get(strategy['model_id'])
            except ServiceError:
                raise ServiceError('MODEL_UNAVAILABLE', '该材料所用识别模型已删除，请改选类别后重试', 409) from None
            config = self.settings.snapshot(profile)
        if (strategy.get('prompt') or '').strip():
            config.prompt = strategy['prompt']
        return config

    def route(self, category):
        """Recognition config for a document category: its model and prompt, else the active model."""
        if not hasattr(self.settings, 'snapshot'):
            return self.settings
        with self.db.lock:
            row = self.db.one('SELECT * FROM categories WHERE name=? AND enabled=1', (category,)) \
                if isinstance(category, str) else None
            profile = None
            if row and row['model_id'] is not None:
                try:
                    profile = ModelProfiles(self.settings).get(row['model_id'])
                except ServiceError:
                    profile = None
            config = self.settings.snapshot(profile)
        if row and row['prompt'].strip():
            config.prompt = row['prompt']
        return config
