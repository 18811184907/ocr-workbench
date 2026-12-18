"""External clients submit pages to the same document and recognition pipelines as the UI."""
import base64
import binascii
import json
import shutil
import threading
import time
from urllib.parse import parse_qs, urlsplit

from .categories import Categories
from .db import now
from .documents import fail, layout_state, page_warnings, document_checks
from .maintenance import operation_guard
from .ocr_client import ServiceError


TERMINAL = {'done', 'partial', 'failed', 'cancelled'}


def status_of(doc, pages):
    if doc.get('split_status') in ('uploading', 'queued', 'splitting'):
        return 'splitting'  # 契约修订 20：服务器仍在拆分 PDF
    states = {page['status'] for page in pages}
    if 'recognizing' in states:
        return 'running'
    if states.intersection(('waiting', 'queued')):
        if doc['category_status'] == 'classifying':
            return 'classifying'
        return 'queued' if states <= {'waiting', 'queued'} else 'running'
    if 'cancelled' in states:
        return 'cancelled'
    if states == {'done'}:
        return 'done'
    return 'failed' if states == {'failed'} else 'partial'


def external_id(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 100:
        fail(message='业务流水号须为 1 至 100 个字符')
    return value


class Jobs:
    def __init__(self, app):
        self.app, self.db = app, app.db
        self.waiters = {}
        self.wait_lock = threading.Lock()

    def project(self, doc):
        rows = self.db.query('SELECT page_no,status,model_text AS text,compare_text,finish_reason,error_code,error_message,updated_at FROM pages '
                             'WHERE document_id=? ORDER BY page_no', (doc['id'],))
        status = status_of(doc, rows)
        warnings = document_checks(self.db, self.app.config, doc, rows)
        pages = [dict(page_no=p['page_no'], status=p['status'], text=p['text'] or '',
                      error_code=p['error_code'], error_message=p['error_message'],
                      warnings=page_warnings(p['finish_reason'], p['text']) + w) for p, w in zip(rows, warnings)]
        candidates = json.loads(doc['classify_result'] or '{}').get('candidates') or []
        classification = dict(source=doc['category_source'], candidates=candidates,
                              p=candidates[0].get('p') if candidates else None)
        code = self.db.one('SELECT code FROM categories WHERE name=?', (doc['category'],))
        return dict(id=doc['id'], name=doc['name'], external_id=doc['external_id'], category=doc['category'],
                    category_code=code['code'] if code else None,
                    layout_mode=layout_state(self.db, doc)['layout_mode'], classification=classification, pages=pages, text='\n\n'.join(p['text'] for p in pages),
                    status=status, created_at=doc['created_at'],
                    finished_at=max(p['updated_at'] for p in rows) if status in TERMINAL else None)

    def find(self, client, job_id):
        doc = self.db.one('SELECT * FROM documents WHERE id=? AND api_client_id=? AND deleted_at IS NULL',
                          (job_id, client['id']))
        if not doc:
            fail('NOT_FOUND', '任务不存在', 404)
        return doc

    def existing(self, client, reference):
        if reference is None:
            return None
        doc = self.db.one('SELECT * FROM documents WHERE api_client_id=? AND external_id=?',
                          (client['id'], reference))
        if doc and doc['deleted_at']:
            fail('NOT_FOUND', '任务已删除', 404)
        return self.project(doc) if doc else None

    def read_job(self, client, job_id, wait):
        if not wait.isascii() or not wait.isdigit() or len(wait) > 2 or int(wait) > 30:
            fail(message='等待秒数须为 0 至 30 的整数')
        deadline = time.monotonic() + int(wait)
        with self.db.lock:
            job = self.project(self.find(client, job_id))
        if not int(wait) or job['status'] in TERMINAL:
            return job
        cid = client['id']
        with self.wait_lock:
            count = self.waiters.get(cid, 0)
            if count >= 10:
                return job
            self.waiters[cid] = count + 1
        try:
            while job['status'] not in TERMINAL:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                time.sleep(min(0.25, remaining))
                with self.db.lock:
                    job = self.project(self.find(client, job_id))
            return job
        finally:
            with self.wait_lock:
                self.waiters[cid] -= 1
                if not self.waiters[cid]:
                    del self.waiters[cid]

    def stage(self, pages, raw, mime, config, staged):
        if not isinstance(pages, list) or not pages:
            fail(message='请提供至少一页图片')
        if len(pages) > config.max_pages:
            fail('TOO_LARGE', '页数超过限制', 413)
        total = 0
        for page in pages:
            if mime == 'application/json':
                if not isinstance(page, dict) or not isinstance(page.get('data'), str):
                    fail(message='请提供 Base64 图片')
                kind = page.get('mime')
                if len(page['data']) > 4 * ((config.max_image_bytes + 2) // 3):
                    fail('TOO_LARGE', '单页图片超过大小限制', 413)
                try:
                    image = base64.b64decode(page['data'], validate=True)
                except (ValueError, binascii.Error):
                    fail(message='图片 Base64 无效')
            else:
                kind, image = mime, raw
            if kind == 'application/pdf':
                fail(message='PDF 请以原始字节提交：请求体为 PDF 文件，Content-Type: application/pdf')
            if kind not in ('image/png', 'image/jpeg', 'image/webp'):
                fail(message='图片类型无效')
            total += len(image)
            if len(image) > config.max_image_bytes or total > config.max_file_bytes:
                fail('TOO_LARGE', '图片超过大小限制', 413)
            if shutil.disk_usage(config.data_dir).free - len(image) < config.min_free_disk_mb * 1024 * 1024:
                fail('DISK_FULL', '数据目录可用空间不足，请联系管理员', 507)
            try:
                item = self.app.storage.stage(image, kind)
            except ServiceError as exc:
                if exc.code == 'UNSUPPORTED_TYPE':
                    fail(message='文件头与图片类型不符')
                raise
            staged.append((item, kind, len(image)))

    def category(self, fields, default):
        # 契约修订 24：可用 category_code（类别编码）指定类别，优先于 category。
        code = fields.get('category_code')
        if code is not None:
            row = None
            if isinstance(code, str) and code:
                row = self.db.one('SELECT name FROM categories WHERE code=? AND enabled=1', (code,))
            if not row:
                fail(message='类别编码无效或类别已停用')
            return row['name']
        category = fields.get('category', default)
        if 'category' in fields and category != '智能识别':
            if not isinstance(category, str) or not self.db.one(
                    'SELECT id FROM categories WHERE name=? AND enabled=1', (category,)):
                fail(message='请选择启用的类别')
        return category

    @staticmethod
    def layout(fields):
        """契约修订 23：可选 layout，JSON 为布尔值，查询串为 true/false/1/0；省略时跟随类别默认值。"""
        value = fields.get('layout')
        if isinstance(value, str):
            value = {'true': True, '1': True, 'false': False, '0': False}.get(value.lower(), value)
        if value is not None and type(value) is not bool:
            fail(message='layout 须为布尔值')
        return value

    def submit_pdf(self, fields, upload, client, ip):
        # 契约修订 20：整份 PDF 由服务器拆页，拆出一页识别一页。
        from .api_clients import charge_pages
        pdf, docs = self.app.pdf, self.app.documents
        if not pdf.available():
            fail('PDF_NOT_SUPPORTED', '服务器未安装 PDF 拆分组件')
        reference = external_id(fields['external_id']) if 'external_id' in fields else None
        layout = self.layout(fields)
        with self.db.lock:
            found = self.existing(client, reference)
        if found:
            return found
        config = self.app.config.snapshot()
        with operation_guard(config.data_dir) as acquired:
            if not acquired:
                raise ServiceError('BUSY', '系统维护中，请稍后重试', 429, True)
            count = pdf.check_upload(upload, config)
            with self.db.transaction():
                if self.db.backend == 'mysql':
                    self.db.one('SELECT id FROM api_clients WHERE id=? FOR UPDATE', (client['id'],))
                existing = self.existing(client, reference)
                if existing:
                    return existing
                category = self.category(fields, 'PDF 文档')
                user = self.db.one('SELECT id,username,role,kind FROM users WHERE id=?', (client['user_id'],))
                doc = docs.create(dict(name=fields.get('name'), category=category, file_category='PDF 文档',
                                       server_split=True, layout=layout), user, ip, config, client['id'], reference)
                pdf.attach(doc, upload, count, user, ip, config,
                           charge=lambda pages: charge_pages(self.db, client, pages))
                job = self.project(self.find(client, doc['id']))
        pdf.wake.set()
        return job

    def submit(self, fields, raw, mime, client, ip):
        from .api_clients import charge_pages
        if mime == 'application/pdf':
            return self.submit_pdf(fields, raw, client, ip)
        reference = external_id(fields['external_id']) if 'external_id' in fields else None
        layout = self.layout(fields)
        with self.db.lock:
            found = self.existing(client, reference)
        if found:
            return found
        config = self.app.config.snapshot()
        staged, committed = [], False
        storage, docs = self.app.storage, self.app.documents
        with operation_guard(config.data_dir) as acquired:
            if not acquired:
                raise ServiceError('BUSY', '系统维护中，请稍后重试', 429, True)
            try:
                self.stage(fields.get('pages') if mime == 'application/json' else [None], raw, mime, config, staged)
                with self.db.transaction():
                    if self.db.backend == 'mysql':
                        self.db.one('SELECT id FROM api_clients WHERE id=? FOR UPDATE', (client['id'],))
                    existing = self.existing(client, reference)
                    if existing:
                        return existing
                    category = self.category(fields, '图片')
                    charge_pages(self.db, client, len(staged))
                    user = self.db.one('SELECT id,username,role,kind FROM users WHERE id=?', (client['user_id'],))
                    doc = docs.create(dict(name=fields.get('name'), category=category, file_category='图片',
                                           page_count=len(staged), layout=layout),
                                      user, ip, config, client['id'], reference)
                    rows = self.db.query('SELECT * FROM pages WHERE document_id=? ORDER BY page_no', (doc['id'],))
                    for page, (item, kind, size) in zip(rows, staged):
                        docs.store_page(doc, page, size, kind, item, storage, user, ip)
                    job = self.project(doc)
                committed = True
                if doc['category_status'] == 'classifying':
                    self.app.classifier.submit(doc['id'])
                else:
                    for page in rows:
                        self.app.worker.enqueue(page['id'])
                return job
            finally:
                for (temporary, path, _), _, _ in staged:
                    storage.discard(temporary)
                    if not committed:
                        storage.delete(path)

    def dispatch(self, method, path, data, raw, mime, client, ip):
        url = urlsplit(path)
        parts = url.path.strip('/').split('/')[2:]
        query = {k: v[-1] for k, v in parse_qs(url.query, keep_blank_values=True).items()}
        method = 'GET' if method == 'HEAD' else method
        if method == 'GET' and parts == ['categories']:
            return Categories(self.app.config).listing(enabled_only=True)
        if parts == ['jobs']:
            if method == 'POST':
                return dict(ok=True, job=self.submit(data if mime == 'application/json' else query,
                                                     raw, mime, client, ip))
            if method == 'GET':
                with self.db.lock:
                    job = self.existing(client, external_id(query.get('external_id')))
                if job:
                    return dict(ok=True, job=job)
        if len(parts) in (2, 3) and parts[0] == 'jobs' and parts[1].isdigit():
            if method == 'GET' and len(parts) == 2:
                return dict(ok=True, job=self.read_job(client, parts[1], query.get('wait', '0')))
            cancel = method == 'POST' and parts[2:] == ['cancel']
            if cancel or (method == 'DELETE' and len(parts) == 2):
                with self.db.transaction():
                    doc = self.find(client, parts[1])
                    user = self.db.one('SELECT id,username FROM users WHERE id=?', (client['user_id'],))
                    self.app.worker.cancel(doc['id'])
                    if cancel:
                        self.app.documents.event('api_job_cancel', doc, user, ip)
                        return dict(ok=True, job=self.project(doc))
                    self.db.execute('UPDATE documents SET deleted_at=?,updated_at=? WHERE id=?',
                                    (now(), now(), doc['id']))
                    self.app.documents.event('api_job_delete', doc, user, ip)
                    return dict(ok=True)
        fail('NOT_FOUND', '任务或接口不存在', 404)
