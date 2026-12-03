"""Material categories: admin-maintained names, descriptions and per-category model routing."""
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

FIELDS = ('name', 'description', 'model_id', 'prompt', 'enabled', 'sort', 'layout_mode')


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
        if names is not None:
            result['model_name'] = names.get(row['model_id']) if row['model_id'] is not None else None
        return result

    def listing(self, enabled_only=False):
        rows = self.db.query('SELECT * FROM categories' + (' WHERE enabled=1' if enabled_only else '')
                             + ' ORDER BY sort,id')
        if enabled_only:
            return dict(ok=True, items=[dict({k: r[k] for k in ('id', 'name', 'description')},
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
            row = self.get(category_id) if category_id is not None else dict(
                description='', model_id=None, prompt='', enabled=1, sort=0, layout_mode=0)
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
