"""Version 2 API dispatch. Body parsing and transport live in app.py."""
import json
import time
import re
import shutil
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from . import audit
from .api_v1 import Jobs
from .admin_api import AdminAPI, pagination
from .db import Database, now
from .documents import ABNORMAL_STATES, KIND_SQL, RECOGNITION_SQL, Documents, apply_override, fail, load_strategy
from .ocr_client import ServiceError


def read_version():
    # 打包遗漏 VERSION 时不应让健康检查报 500。
    try:
        return (Path(__file__).resolve().parent.parent / 'VERSION').read_text(encoding='utf-8').strip()
    except OSError:
        return 'unknown'
from .ocr_client import validate_page
from .queue_worker import QueueWorker
from .categories import Categories
from .classify import Classifier
from .retention import Retention
from .security import Security, public_user, token_hash
from .maintenance import operation_guard
from .storage import Storage
from .pdf_jobs import PdfSplitter
from .runtime_settings import RuntimeSettings
from .workbook import MIME as WORKBOOK_MIME


ROUTES = {
    'GET': (r'health', r'auth/me', r'batches/current', r'documents', r'documents/(merge|workbook)', r'documents/\d+',
            r'documents/\d+/(ledger|workbook)', r'pages/\d+/image',
            r'admin/users', r'admin/audit', r'admin/audit/export', r'admin/settings', r'admin/stats', r'admin/models',
            r'categories', r'admin/categories', r'admin/api-clients', r'v1/categories', r'v1/jobs', r'v1/jobs/\d+'),
    'POST': (r'auth/login', r'auth/logout', r'auth/password', r'batches/\d+/close', r'documents',
             r'documents/\d+/(cancel|review|export|recognize|classification|pdf)', r'documents/classification/batch',
             r'documents/(export|duplicates)',
             r'documents/\d+/pages/\d+/(restore|retry|region|split)',
             r'admin/users', r'admin/users/\d+/reset-password', r'admin/settings/test-model', r'admin/models', r'admin/models/test',
             r'admin/categories', r'admin/api-clients', r'admin/api-clients/\d+/rotate', r'v1/jobs', r'v1/jobs/\d+/cancel'),
    'PUT': (r'documents/\d+', r'documents/\d+/(order|favorite)', r'documents/\d+/pages/\d+/(image|text)', r'admin/users/\d+', r'admin/settings', r'admin/models/active', r'admin/models/\d+',
            r'admin/categories/\d+', r'admin/api-clients/\d+'),
    'DELETE': (r'documents/\d+', r'admin/models/\d+', r'admin/categories/\d+', r'v1/jobs/\d+'),
}


def route_exists(method, path):
    if method == 'HEAD':
        method = 'GET'
    return path.startswith('/api/') and any(re.fullmatch(pattern, path[5:]) for pattern in ROUTES.get(method, ()))


class Application:
    def __init__(self, config):
        self.config = config
        self.db = Database.from_config(config)
        self.config = config = RuntimeSettings(self.db, config)
        self.storage = Storage(config.data_dir)
        self.security = Security(self.db, config)
        self.worker = QueueWorker(self.db, self.storage, config)
        self.documents = Documents(self.db, self.worker)
        self.classifier = Classifier(self.worker)
        self.admin = AdminAPI(self)
        self.v1_jobs = Jobs(self)
        self.retention = Retention(self.db, self.storage, config)
        self.pdf = PdfSplitter(self)
        self.history_views = {}
        self.worker.start()
        self.classifier.start()
        self.retention.start()
        self.pdf.start()

    def close(self):
        self.retention.stop()
        self.pdf.stop()
        self.classifier.stop()
        self.worker.stop(10)
        self.db.close()

    def layout_available(self):
        """契约修订 23：管理员已选定版面分析服务时，上传界面才显示「复杂版面」开关。"""
        layout_id = getattr(self.config, 'layout_model_id', -1)
        return layout_id != -1 and self.db.one(
            "SELECT id FROM model_profiles WHERE id=? AND protocol='paddlex_layout'", (layout_id,)) is not None

    def event(self, action, user, ip, detail=None):
        audit.write(self.db, action, user, ip, detail=detail)

    def dispatch(self, method, path, data, raw, mime, token, ip, agent):
        if method == 'HEAD':
            method = 'GET'
        parsed = urlsplit(path)
        parts = parsed.path.strip('/').split('/')[1:]
        query = {k: v[-1] for k, v in parse_qs(parsed.query, keep_blank_values=True).items()}
        if method in ('GET', 'HEAD') and parts == ['health']:
            return dict(ok=True, version=read_version(), db=self.db.backend,
                        mode='mock' if self.config.mock else 'live'), None, None
        if method == 'POST' and parts == ['auth', 'login']:
            if not isinstance(data.get('username'), str) or not isinstance(data.get('password'), str):
                fail()
            sid, user = self.security.login(data['username'], data['password'], ip, agent)
            return dict(ok=True, user=public_user(user)), sid, user
        user = self.security.authenticate(token)
        if user['must_change_password'] and parts[:1] != ['auth']:
            fail('PASSWORD_CHANGE_REQUIRED', '请先修改初始密码', 403)
        if parts[:1] == ['auth']:
            if method == 'GET' and parts == ['auth', 'me']:
                return dict(ok=True, user=public_user(user), settings=dict(
                    model_label=self.config.snapshot().model_label,
                    classify_enabled=self.config.classify_enabled, classify_threshold=self.config.classify_threshold,
                    image_retention_days=self.config.image_retention_days, session_idle_minutes=self.config.session_idle_minutes,
                    capabilities=dict(server_pdf=self.pdf.available(), layout=self.layout_available()),
                    limits={k: getattr(self.config, k) for k in ('max_image_bytes', 'max_pages', 'max_file_bytes',
                        'pdf_long_edge', 'image_long_edge', 'password_min_length', 'password_require_mix',
                        'export_merge_limit')})), None, user
            if method == 'POST' and parts == ['auth', 'logout']:
                self.security.logout(token)
                return dict(ok=True), '', user
            if method == 'POST' and parts == ['auth', 'password']:
                if not all(isinstance(data.get(k), str) for k in ('old_password', 'new_password')):
                    fail()
                self.security.change_password(user, token, data['old_password'], data['new_password'], ip=ip)
                return dict(ok=True), None, user
            fail('NOT_FOUND', '接口不存在', 404)
        # Synchronous model requests must run without a database transaction held.
        if (method == 'POST' and len(parts) == 5 and parts[0] == 'documents' and parts[2] == 'pages'
                and parts[1].isdigit() and parts[3].isdigit() and parts[4] in ('region', 'split')):
            handler = self.region if parts[4] == 'region' else self.split
            return handler(parts, data, user, ip), None, user
        if method == 'POST' and parts in (['admin', 'settings', 'test-model'], ['admin', 'models', 'test']):
            return self.admin.dispatch(method, parts[1:], data, query, user, ip), None, user
        if method == 'POST' and len(parts) == 3 and parts[0] == 'documents' and parts[2] == 'pdf' and parts[1].isdigit():
            with operation_guard(self.config.data_dir) as acquired:
                if not acquired:
                    raw.discard()
                    raise ServiceError('BUSY', '系统维护中，请稍后重试', 429, True)
                return self.pdf.upload(parts[1], raw, user, ip), None, user
        if (method == 'PUT' and len(parts) == 5 and parts[0] == 'documents'
                and parts[2] == 'pages' and parts[4] == 'image'
                and parts[1].isdigit() and parts[3].isdigit()):
            with operation_guard(self.config.data_dir) as acquired:
                if not acquired:
                    raise ServiceError('BUSY', '系统维护中，请稍后重试', 429, True)
                result = self.upload_staged(parts, raw, mime, user, ip)
            return result, None, user
        if (method == 'GET' and len(parts) == 3 and parts[0] == 'documents' and parts[2] == 'workbook'
                and parts[1].isdigit()):
            # 大材料生成 Excel 要几秒，只在取数时持有数据库锁。
            return (200, self.documents.workbook(parts[1], user), WORKBOOK_MIME), None, user
        if method == 'GET' and parts in (['documents', 'merge'], ['documents', 'workbook']):
            ids = query.get('ids', '').split(',')
            if not all(re.fullmatch(r'[1-9][0-9]{0,17}', v) for v in ids):
                fail()
            ids = [int(v) for v in ids]
            if parts[1] == 'merge':
                return dict(ok=True, merge=self.documents.merge_check(ids, user)), None, user
            return (200, self.documents.merged_workbook(ids, user), WORKBOOK_MIME), None, user
        with self.db.transaction():
            if parts[:1] == ['admin']:
                return self.admin.dispatch(method, parts[1:], data, query, user, ip), None, user
            return self.resources(method, parts, data, query, raw, mime, user, ip, token), None, user

    def region(self, parts, data, user, ip):
        with self.db.transaction():
            doc = self.documents.get(parts[1], user, True)
            self.documents.require_routed(doc)
            page = self.documents.page(doc, parts[3])
        payload = dict(image=data.get('image'), filename=doc['name'], page=page['page_no'], pages=doc['page_count'], request_id='region-{}'.format(page['id']))
        size = validate_page(payload, self.config)
        started = time.monotonic()
        text, _, _ = self.worker.region(payload, size, user['id'])
        with self.db.lock:
            if self.worker.closed.is_set():
                fail('BUSY', '服务已关闭，请重新发起识别', 503)
            self.documents.event('region_recognize', doc, user, ip, page)
        return dict(ok=True, text=text, latency_ms=int((time.monotonic() - started) * 1000))

    def split(self, parts, data, user, ip):
        docs = self.documents
        with self.db.transaction():
            doc = docs.get(parts[1], user, True)
            docs.require_routed(doc)
            page = docs.page(doc, parts[3])
            if page['status'] not in ('truncated', 'done', 'empty'):
                fail('BUSY', '当前页状态不允许分段识别，请稍后重试', 409)
            docs.check_version(data, page, doc, user)
            strips = data.get('strips')
            if not isinstance(strips, list) or not 2 <= len(strips) <= 4:
                fail('BAD_REQUEST', '请提供 2 至 4 张分段图片', 400)
            # 分段重识别与整页识别一样，按材料固定的策略（含管理员指定的模型）选模型和提示词。
            strategy = load_strategy(doc)
            routes = Categories(self.config)
            config = routes.route_strategy(strategy) if strategy is not None else routes.route(doc['category'])
            payloads = [dict(image=image, filename=doc['name'], page=page['page_no'],
                             pages=doc['page_count'], request_id='split-{}-{}'.format(page['id'], i + 1))
                        for i, image in enumerate(strips)]
            sizes = [validate_page(payload, config) for payload in payloads]
            # The mock long marker represents a full page hitting its token cap.
            # A strip has a separate synthetic filename so it can complete normally.
            if config.mock:
                for payload in payloads:
                    payload['filename'] = doc['name'].replace('long', 'strip')
            self.db.execute("UPDATE pages SET regions=NULL,status='recognizing',updated_at=? WHERE id=?", (now(), page['id']))
        started = time.monotonic()
        try:
            text, finish, status = self.worker.split(payloads, sizes, config)
            with self.db.transaction():
                current = self.db.one('SELECT * FROM pages WHERE id=?', (page['id'],))
                latest_doc = docs.get(doc['id'], user, True)
                if self.worker.closed.is_set() or current['status'] != 'recognizing' or current['attempts'] != page['attempts']:
                    fail('BUSY', '页面状态已变化，请刷新后重试', 409)
                unchanged = current['text'] == current['model_text'] or current['text'] is None
                self.db.execute('UPDATE pages SET regions=NULL,status=?,model_text=?,text=?,finish_reason=?,latency_ms=?, '
                                'model_label=?,error_code=NULL,error_message=NULL,version=version+1,updated_at=? WHERE id=?',
                                (status, text, text if unchanged else current['text'], finish,
                                 int((time.monotonic() - started) * 1000), config.model_label, now(), page['id']))
                docs.reset_review(latest_doc, user, ip)
                self.db.execute('UPDATE documents SET updated_at=? WHERE id=?', (now(), doc['id']))
                docs.event('recognize_split', latest_doc, user, ip, current,
                           detail={'strips': len(strips), 'status': status})
                self.worker.last_ok_at, self.worker.last_error = now(), None
                return dict(ok=True, page=docs.page_detail(self.db.one('SELECT * FROM pages WHERE id=?', (page['id'],))))
        except Exception as exc:
            # Claim changes no text/version, so concurrent manual saves survive rollback.
            with self.db.transaction():
                self.db.execute('UPDATE pages SET status=?,updated_at=? WHERE id=? '
                                "AND status='recognizing' AND attempts=?",
                                (page['status'], page['updated_at'], page['id'], page['attempts']))
            if isinstance(exc, ServiceError):
                raise ServiceError(exc.code, '分段识别失败，请重试或联系管理员', exc.status, exc.retryable) from None
            raise ServiceError('INTERNAL', '分段识别失败，请重试或联系管理员', 500) from None

    def audit_view(self, doc, user, ip, token):
        if user['role'] != 'admin' or user['id'] == doc['user_id']:
            return
        current = time.monotonic()
        # At most one key per active (session, document) access in the last ten minutes.
        self.history_views = {key: stamp for key, stamp in self.history_views.items() if current - stamp < 600}
        key = (token_hash(token), doc['id'])
        if key not in self.history_views:
            self.documents.event('view_history_document', doc, user, ip)
            self.history_views[key] = current

    def resources(self, method, parts, data, query, raw, mime, user, ip, token=''):
        docs = self.documents
        if parts == ['batches', 'current'] and method == 'GET':
            batch = docs.current(user, ip)
            rows = self.db.query('SELECT id FROM documents WHERE batch_id=? AND deleted_at IS NULL ORDER BY id', (batch['id'],))
            return dict(ok=True, batch={k: batch[k] for k in ('id', 'status', 'created_at')},
                        documents=[docs.summary(docs.get(d['id'], user), user) for d in rows])
        if len(parts) == 3 and parts[0] == 'batches' and parts[2] == 'close' and method == 'POST':
            batch = self.db.one('SELECT * FROM batches WHERE id=? AND user_id=?', (parts[1], user['id']))
            if not batch:
                fail('NOT_FOUND', '作业不存在', 404)
            if batch['status'] != 'open':
                fail('CONFLICT', '作业已结束', 409)
            documents = self.db.query('SELECT id FROM documents WHERE batch_id=? AND deleted_at IS NULL', (batch['id'],))
            busy = self.db.one("SELECT COUNT(*) n FROM pages p JOIN documents d ON d.id=p.document_id WHERE d.batch_id=? "
                               "AND p.status IN ('queued','recognizing')", (batch['id'],))['n']
            if busy and data.get('force') is not True:
                fail('BUSY_BATCH', '仍有识别任务进行中', 409)
            for doc in documents:
                self.worker.cancel(doc['id'])
            summaries = [docs.summary(docs.get(d['id'], user), user) for d in documents]
            self.db.execute("UPDATE batches SET status='closed',closed_at=? WHERE id=?", (now(), batch['id']))
            audit.write(self.db, 'batch_close', user, ip, batch_id=batch['id'])
            return dict(ok=True, summary=dict(total=len(summaries), reviewed=sum(d['review_status'] == 'reviewed' for d in summaries),
                        pending=sum(d['review_status'] == 'pending' for d in summaries),
                        needs=sum(d['recognition'] == 'needs' for d in summaries), exported=sum(d['export_count'] > 0 for d in summaries)))
        if parts == ['categories'] and method == 'GET':
            return Categories(self.config).listing(enabled_only=True)
        if parts == ['documents', 'classification', 'batch'] and method == 'POST':
            return dict(ok=True, ids=self.classifier.batch(data, user, ip))
        if parts == ['documents', 'duplicates'] and method == 'POST':
            return dict(ok=True, duplicates=docs.duplicates(data.get('hashes'), user))
        if parts == ['documents', 'export'] and method == 'POST':
            ids = data.get('ids')
            if type(ids) is not list or any(type(v) is not int for v in ids):
                fail()
            chosen = docs.merge_documents(ids, user)
            for doc in chosen:
                self.db.execute('UPDATE documents SET export_count=export_count+1 WHERE id=?', (doc['id'],))
                docs.event('export', doc, user, ip, detail={'format': 'xlsx', 'masked': False, 'merged': len(chosen)})
            return dict(ok=True)
        if parts == ['documents']:
            if method == 'POST':
                return dict(ok=True, document=docs.create(data, user, ip, self.config))
            if method == 'GET':
                return self.history(query, user)
        if len(parts) == 3 and parts[0] == 'pages' and parts[2] == 'image' and method == 'GET':
            page = self.db.one('SELECT * FROM pages WHERE id=?', (parts[1],))
            if not page:
                fail('NOT_FOUND', '页不存在', 404)
            doc = docs.get(page['document_id'], user)
            self.audit_view(doc, user, ip, token)
            if page['image_purged_at']:
                fail('IMAGE_PURGED', '原件已按保留期限清理', 410)
            if not page['image_path']:
                fail('NOT_FOUND', '尚未上传原件', 404)
            return (200, self.storage.read(page['image_path']), page['image_mime'])
        if len(parts) >= 2 and parts[0] == 'documents' and parts[1].isdigit():
            doc = docs.get(parts[1], user, edit=method not in ('GET', 'HEAD') and parts[2:] not in (['export'], ['favorite']))
            if len(parts) == 2:
                if method == 'GET':
                    self.audit_view(doc, user, ip, token)
                    return dict(ok=True, document=docs.summary(doc, user, True))
                if method == 'PUT':
                    return dict(ok=True, document=docs.update(doc, data, user, ip))
                if method == 'DELETE':
                    self.worker.cancel(doc['id'])
                    self.db.execute('UPDATE documents SET deleted_at=?,updated_at=? WHERE id=?', (now(), now(), doc['id']))
                    docs.event('document_delete', doc, user, ip)
                    return dict(ok=True)
            if len(parts) == 3:
                action = parts[2]
                if method == 'POST' and action == 'classification':
                    return dict(ok=True, document=self.classifier.answer(doc['id'], data, user, ip))
                if method == 'GET' and action == 'ledger':
                    return dict(ok=True, ledger=docs.ledger(doc))
                if method == 'PUT' and action == 'favorite':
                    favorite = data.get('favorite')
                    if type(favorite) is not bool:
                        fail()
                    if favorite:
                        self.db.insert_ignore('favorites', ('user_id', 'document_id', 'created_at'),
                                        (user['id'], doc['id'], now()))
                    else:
                        self.db.execute('DELETE FROM favorites WHERE user_id=? AND document_id=?', (user['id'], doc['id']))
                    docs.event('favorite', doc, user, ip, detail={'favorite': favorite})
                    return dict(ok=True, favorite=favorite)
                if method == 'POST' and action == 'recognize':
                    with operation_guard(self.config.data_dir) as acquired:
                        if not acquired:
                            raise ServiceError('BUSY', '系统维护中，请稍后重试', 429, True)
                        return self.recognize_document(doc, data, user, ip)
                if method == 'PUT' and action == 'order':
                    return dict(ok=True, document=docs.reorder(doc, data, user, ip))
                if method == 'POST' and action == 'cancel':
                    self.worker.cancel(doc['id'])
                    docs.event('cancel', doc, user, ip)
                    return dict(ok=True, document=docs.summary(docs.get(doc['id'], user), user, True))
                if method == 'POST' and action == 'review':
                    docs.check_version(data, doc, doc, user)
                    if type(data.get('acknowledged_warnings')) is not bool:
                        fail()
                    pages = self.db.query('SELECT status,text FROM pages WHERE document_id=?', (doc['id'],))
                    if any(p['status'] != 'done' and not (p['status'] in ('empty', 'truncated')
                           and data['acknowledged_warnings'] and (p['text'] or '').strip()) for p in pages):
                        fail('NOT_READY', '仍有未完成或需要处理的页', 409)
                    self.db.execute("UPDATE documents SET review_status='reviewed',reviewed_at=? WHERE id=?", (now(), doc['id']))
                    if doc['review_status'] != 'reviewed':
                        docs.touch(doc)
                    docs.event('review_confirm', doc, user, ip)
                    return dict(ok=True, document=docs.summary(docs.get(doc['id'], user), user, True))
                if method == 'POST' and action == 'export':
                    if data.get('format') not in ('txt', 'md', 'json', 'fields', 'tables', 'ledger', 'xlsx') or type(data.get('masked')) is not bool:
                        fail()
                    self.db.execute('UPDATE documents SET export_count=export_count+1 WHERE id=?', (doc['id'],))
                    docs.event('export', doc, user, ip, detail={'format': data['format'], 'masked': data['masked']})
                    return dict(ok=True)
            if len(parts) == 5 and parts[2] == 'pages' and parts[3].isdigit():
                return self.page_action(method, parts[4], doc, docs.page(doc, parts[3]), data, raw, mime, user, ip)
        fail('NOT_FOUND', '接口不存在', 404)

    def page_action(self, method, action, doc, page, data, raw, mime, user, ip):
        docs = self.documents
        if method == 'PUT' and action == 'text':
            docs.check_version(data, page, doc, user)
            return dict(ok=True, page=docs.save_text(doc, page, data.get('text'), user, ip))
        if method == 'POST' and action == 'restore':
            return dict(ok=True, page=docs.save_text(doc, page, page['model_text'] or '', user, ip, True))
        if method == 'POST' and action == 'retry':
            # Nonblocking acquisition avoids lock inversion with cleanup/backup.
            with operation_guard(self.config.data_dir) as acquired:
                if not acquired:
                    raise ServiceError('BUSY', '系统维护中，请稍后重试', 429, True)
                return self.retry_page(doc, page, user, ip)
        fail('NOT_FOUND', '接口不存在', 404)

    def upload_staged(self, parts, raw, mime, user, ip):
        # Validate authorization and state before disk work, then recheck in the short commit.
        with self.db.lock:
            doc = self.documents.get(parts[1], user, True)
            page = self.documents.page(doc, parts[3])
            self.check_upload_state(page)
        if len(raw) > self.config.max_file_bytes:
            fail('TOO_LARGE', '文件超过大小限制', 413)
        if shutil.disk_usage(self.config.data_dir).free - len(raw) < self.config.min_free_disk_mb * 1024 * 1024:
            fail('DISK_FULL', '数据目录可用空间不足，请联系管理员', 507)
        temporary, path, sha = self.storage.stage(raw, mime)
        committed = False
        old_path = None
        try:
            with self.db.transaction():
                doc = self.documents.get(parts[1], user, True)
                page = self.documents.page(doc, parts[3])
                self.check_upload_state(page)
                old_path = page['image_path']
                routed = self.documents.store_page(doc, page, raw_size=len(raw), mime=mime,
                                                   staged=(temporary, path, sha), storage=self.storage,
                                                   user=user, ip=ip)
                result = dict(ok=True, page=self.documents.page_detail(self.documents.page(doc, page['page_no'])))
            committed = True
        finally:
            self.storage.discard(temporary)
            if not committed:
                self.storage.delete(path)
        if routed:
            self.worker.enqueue(page['id'])
        elif doc['category_status'] == 'classifying' and page['page_no'] == 1:
            self.classifier.submit(doc['id'])
        if old_path:
            self.storage.delete(old_path)
        return result

    @staticmethod
    def check_upload_state(page):
        if page['status'] in ('queued', 'recognizing', 'cancelled'):
            fail('CONFLICT', '页状态不允许上传，请先取消或重试', 409)

    def retry_page(self, doc, page, user, ip):
        docs = self.documents
        if page['status'] not in ABNORMAL_STATES + ('done',):
            fail('CONFLICT', '当前页状态不能重试', 409)
        if page['status'] == 'done' and (page['text'] or '') != (page['model_text'] or ''):
            fail('MANUAL_EDIT', '本页含人工修改，请先恢复模型原文或导出后再重新识别', 409)
        if not page['image_path'] and not page['image_purged_at']:
            # 契约修订 2：未上传就被取消的页，重试后回到待上传，由前端重新上传图片。
            self.db.execute("UPDATE pages SET status='waiting',error_code=NULL,error_message=NULL,version=version+1,updated_at=? WHERE id=?", (now(), page['id']))
            docs.reset_review(doc, user, ip)
            docs.event('retry', doc, user, ip, page)
            return dict(ok=True, page=docs.page_detail(docs.page(doc, page['page_no'])))
        if page['image_purged_at'] or not page['image_path']:
            fail('IMAGE_PURGED', '原件不可用，请重新上传', 410)
        routed = doc['category_status'] in (None, 'routed')
        self.db.execute("UPDATE pages SET status=?,error_code=NULL,error_message=NULL,version=version+1,updated_at=? "
                        "WHERE id=?", ('queued' if routed else 'waiting', now(), page['id']))
        docs.reset_review(doc, user, ip)
        docs.event('retry', doc, user, ip, page)
        if routed:
            self.worker.enqueue(page['id'])
        elif page['page_no'] == 1 and doc['category_status'] == 'classifying':
            self.classifier.submit(doc['id'])
        return dict(ok=True, page=docs.page_detail(docs.page(doc, page['page_no'])))

    def recognize_document(self, doc, data, user, ip):
        self.documents.require_routed(doc)
        scope, layout = data.get('scope'), data.get('layout')
        if scope not in ('all', 'abnormal', 'page') or (layout is not None and type(layout) is not bool):
            fail()
        page_no = data.get('page_no')
        if scope == 'page' and (type(page_no) is not int or page_no < 1):
            fail()
        pages = self.db.query('SELECT * FROM pages WHERE document_id=? ORDER BY page_no', (doc['id'],))
        if scope == 'page':
            targets = [p for p in pages if p['page_no'] == page_no]
            if not targets:
                fail('NOT_FOUND', '页不存在', 404)
        else:
            targets = pages if scope == 'all' else [p for p in pages if p['status'] in ABNORMAL_STATES]
        edited = [p['page_no'] for p in targets if (p['text'] or '') != (p['model_text'] or '')]
        if edited:
            raise ServiceError('MANUAL_EDIT', '目标页含人工修改，请先恢复模型原文或导出后再重新识别',
                               409, details={'pages': edited})
        if any(p['status'] in ('queued', 'recognizing') for p in pages):
            fail('BUSY_DOCUMENT', '材料正在识别，请稍后重试', 409)
        if not targets:
            fail('BAD_REQUEST', '没有可重新识别的页', 400)
        if any(p['image_purged_at'] for p in targets):
            fail('IMAGE_PURGED', '原件已清理，请重新上传', 410)
        if any(not p['image_path'] for p in targets):
            fail('BAD_REQUEST', '目标页尚未上传原件，请先上传', 400)
        strategy = self._switch_layout(doc, layout) if layout is not None else None
        # All validation precedes changes; dispatch holds the transaction and DB lock.
        stamp = now()
        if strategy is not None:
            self.db.execute("UPDATE documents SET strategy=?,layout_mode=?,layout_source='user',updated_at=? WHERE id=?",
                            (json.dumps(strategy, ensure_ascii=False), int(layout), stamp, doc['id']))
        for page in targets:
            self.db.execute("UPDATE pages SET status='queued',error_code=NULL,error_message=NULL,"
                            'version=version+1,updated_at=? WHERE id=?', (stamp, page['id']))
        self.documents.reset_review(doc, user, ip)
        detail = {'scope': scope, 'pages': [p['page_no'] for p in targets]}
        if layout is not None:
            detail['layout'] = layout
        self.documents.event('recognize_request', doc, user, ip, detail=detail)
        result = dict(ok=True, document=self.documents.summary(self.documents.get(doc['id'], user), user, True))
        for page in targets:
            self.worker.enqueue(page['id'])
        return result

    def _switch_layout(self, doc, layout):
        """契约修订 25：重新识别时改用（或停用）版面分析，改写本材料固定的识别策略；模型与提示词保持不变。"""
        fresh = apply_override(self.db, doc['id'], Categories(self.config).strategy(doc['category'], layout), layout)
        if fresh is None:
            fail('LAYOUT_UNAVAILABLE', '未配置版面分析服务，请管理员在「模型配置」中选择版面分析服务', 409)
        strategy = load_strategy(doc) or fresh
        strategy = dict(strategy, layout=layout, layout_model_id=fresh['layout_model_id'] if layout else -1)
        if layout:
            row = self.db.one('SELECT protocol FROM model_profiles WHERE id=?', (strategy['layout_model_id'],))                 if strategy['layout_model_id'] not in (-1, None) else None
            if not row or row['protocol'] != 'paddlex_layout':
                fail('LAYOUT_UNAVAILABLE', '未配置版面分析服务，请管理员在「模型配置」中选择版面分析服务', 409)
        return strategy

    def history(self, query, user):
        allowed = {'mine': ('1',), 'favorite': ('1',), 'kind': ('pdf', 'image'),
                   'order': ('asc', 'desc'), 'recognition': ('waiting', 'running', 'needs', 'done')}
        for key, values in allowed.items():
            if key in query and query[key] not in values:
                fail()
        clauses, params = ['d.deleted_at IS NULL'], []
        if user['role'] != 'admin' or query.get('mine') == '1':
            clauses.append('d.user_id=?')
            params.append(user['id'])
        if user['role'] == 'admin' and query.get('user_id'):
            clauses.append('d.user_id=?')
            params.append(query['user_id'])
        if user['role'] == 'admin' and 'api_client_id' in query:
            source_id = query['api_client_id']
            if source_id == '0':
                clauses.append('d.api_client_id IS NULL')
            elif re.fullmatch(r'[1-9][0-9]{0,17}', source_id):
                clauses.append('d.api_client_id=?')
                params.append(int(source_id))
            else:
                fail()
        if query.get('favorite') == '1':
            clauses.append('EXISTS(SELECT 1 FROM favorites fav WHERE fav.document_id=d.id AND fav.user_id=?)')
            params.append(user['id'])
        if query.get('kind'):
            clauses.append(KIND_SQL + '=?')
            params.append(query['kind'])
        for key in ('category', 'review_status'):
            if query.get(key):
                clauses.append('d.' + key + '=?')
                params.append(query[key])
        if query.get('q'):
            clauses.append("d.name LIKE ? ESCAPE '!'")
            escaped = query['q'].replace('!', '!!').replace('%', '!%').replace('_', '!_')
            params.append('%' + escaped + '%')
        for key, op in [('from', '>='), ('to', '<=')]:
            if query.get(key):
                clauses.append('substr(d.created_at,1,10)' + op + '?')
                params.append(query[key][:10])
        prefix = 'WITH filtered AS (SELECT d.id FROM documents d WHERE ' + ' AND '.join(clauses) + ') '
        aggregate = ("SELECT document_id," + RECOGNITION_SQL + " recognition "
                     "FROM pages WHERE document_id IN (SELECT id FROM filtered) GROUP BY document_id")
        clauses = []
        if query.get('recognition'):
            clauses.append("COALESCE(p.recognition,'waiting')=?")
            params.append(query['recognition'])
        source = ' FROM documents d JOIN filtered f ON f.id=d.id LEFT JOIN (' + aggregate + ') p ON p.document_id=d.id'
        if clauses:
            source += ' WHERE ' + ' AND '.join(clauses)
        total = self.db.one(prefix + 'SELECT COUNT(*) n' + source, params)['n']
        page, size = pagination(query)
        order = query.get('order', 'desc').upper()
        rows = self.db.query(prefix + 'SELECT d.id,(SELECT c.name FROM api_clients c WHERE c.id=d.api_client_id) api_client' + source + ' ORDER BY d.created_at ' + order + ',d.id ' + order + ' LIMIT ? OFFSET ?',
                             params + [size, (page - 1) * size])
        items = [dict(self.documents.summary(self.documents.get(r['id'], user), user), api_client=r['api_client'])
                 for r in rows]
        return dict(ok=True, items=items, total=total, page=page, page_size=size)
