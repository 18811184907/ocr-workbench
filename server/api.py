"""Version 2 API dispatch. Body parsing and transport live in app.py."""
import time
import re
from urllib.parse import parse_qs, urlsplit

from . import audit
from .admin_api import AdminAPI, pagination
from .db import Database, now
from .documents import Documents, fail
from .ocr_client import validate_page
from .queue_worker import QueueWorker
from .retention import Retention
from .security import Security, public_user
from .storage import Storage


ROUTES = {
    'GET': (r'health', r'auth/me', r'batches/current', r'documents', r'documents/\d+', r'pages/\d+/image',
            r'admin/users', r'admin/audit', r'admin/audit/export', r'admin/settings', r'admin/stats'),
    'POST': (r'auth/login', r'auth/logout', r'auth/password', r'batches/\d+/close', r'documents',
             r'documents/\d+/(cancel|review|export)', r'documents/\d+/pages/\d+/(restore|retry|region)',
             r'admin/users', r'admin/users/\d+/reset-password'),
    'PUT': (r'documents/\d+', r'documents/\d+/order', r'documents/\d+/pages/\d+/(image|text)', r'admin/users/\d+', r'admin/settings'),
    'DELETE': (r'documents/\d+',),
}


def route_exists(method, path):
    if method == 'HEAD':
        method = 'GET'
    return path.startswith('/api/') and any(re.fullmatch(pattern, path[5:]) for pattern in ROUTES.get(method, ()))


class Application:
    def __init__(self, config):
        self.config = config
        self.db = Database(config.data_dir)
        self.storage = Storage(config.data_dir)
        self.security = Security(self.db, config)
        self.worker = QueueWorker(self.db, self.storage, config)
        self.documents = Documents(self.db, self.worker)
        self.admin = AdminAPI(self)
        self.retention = Retention(self.db, self.storage)
        self.worker.start()
        self.retention.start()

    def close(self):
        self.retention.stop()
        self.worker.stop(10)
        self.db.close()

    def event(self, action, user, ip, detail=None):
        audit.write(self.db, action, user, ip, detail=detail)

    def dispatch(self, method, path, data, raw, mime, token, ip, agent):
        if method == 'HEAD':
            method = 'GET'
        parsed = urlsplit(path)
        parts = parsed.path.strip('/').split('/')[1:]
        query = {k: v[-1] for k, v in parse_qs(parsed.query).items()}
        if method in ('GET', 'HEAD') and parts == ['health']:
            return dict(ok=True, version='2.0.0', mode='mock' if self.config.mock else 'live'), None, None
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
                settings = self.admin.settings()
                return dict(ok=True, user=public_user(user), settings=dict(
                    image_retention_days=settings['image_retention_days'], session_idle_minutes=settings['session_idle_minutes'],
                    limits={k: getattr(self.config, k) for k in ('max_image_bytes', 'max_pages', 'max_file_bytes')})), None, user
            if method == 'POST' and parts == ['auth', 'logout']:
                self.security.logout(token)
                return dict(ok=True), '', user
            if method == 'POST' and parts == ['auth', 'password']:
                if not all(isinstance(data.get(k), str) for k in ('old_password', 'new_password')):
                    fail()
                self.security.change_password(user, token, data['old_password'], data['new_password'], ip=ip)
                return dict(ok=True), None, user
            fail('NOT_FOUND', '接口不存在', 404)
        # Region model requests must run without a database transaction held.
        if method == 'POST' and len(parts) == 5 and parts[0] == 'documents' and parts[2] == 'pages' and parts[4] == 'region':
            return self.region(parts, data, user, ip), None, user
        with self.db.transaction():
            if parts[:1] == ['admin']:
                return self.admin.dispatch(method, parts[1:], data, query, user, ip), None, user
            return self.resources(method, parts, data, query, raw, mime, user, ip), None, user

    def region(self, parts, data, user, ip):
        with self.db.transaction():
            doc = self.documents.get(parts[1], user, True)
            page = self.documents.page(doc, parts[3])
        payload = dict(image=data.get('image'), filename=doc['name'], page=page['page_no'], pages=doc['page_count'], request_id='region')
        size = validate_page(payload, self.config)
        started = time.monotonic()
        text, _, _ = self.worker.region(payload, size)
        with self.db.lock:
            if self.worker.closed.is_set():
                fail('BUSY', '服务已关闭，请重新发起识别', 503)
            self.documents.event('region_recognize', doc, user, ip, page)
        return dict(ok=True, text=text, latency_ms=int((time.monotonic() - started) * 1000))

    def resources(self, method, parts, data, query, raw, mime, user, ip):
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
        if parts == ['documents']:
            if method == 'POST':
                return dict(ok=True, document=docs.create(data, user, ip, self.config))
            if method == 'GET':
                return self.history(query, user)
        if len(parts) == 3 and parts[0] == 'pages' and parts[2] == 'image' and method == 'GET':
            page = self.db.one('SELECT * FROM pages WHERE id=?', (parts[1],))
            if not page:
                fail('NOT_FOUND', '页不存在', 404)
            docs.get(page['document_id'], user)
            if page['image_purged_at']:
                fail('IMAGE_PURGED', '原件已按保留期限清理', 410)
            if not page['image_path']:
                fail('NOT_FOUND', '尚未上传原件', 404)
            return (200, self.storage.read(page['image_path']), page['image_mime'])
        if len(parts) >= 2 and parts[0] == 'documents' and parts[1].isdigit():
            doc = docs.get(parts[1], user, edit=method not in ('GET', 'HEAD') and parts[2:] != ['export'])
            if len(parts) == 2:
                if method == 'GET':
                    if not doc['editable']:
                        docs.event('view_history_document', doc, user, ip)
                    return dict(ok=True, document=docs.summary(doc, user, True))
                if method == 'PUT':
                    return dict(ok=True, document=docs.update(doc, data, user, ip))
                if method == 'DELETE':
                    self.worker.cancel(doc['id'])
                    self.db.execute('UPDATE documents SET deleted_at=?,updated_at=?,version=version+1 WHERE id=?', (now(), now(), doc['id']))
                    docs.event('document_delete', doc, user, ip)
                    return dict(ok=True)
            if len(parts) == 3:
                action = parts[2]
                if method == 'PUT' and action == 'order':
                    return dict(ok=True, document=docs.reorder(doc, data, user, ip))
                if method == 'POST' and action == 'cancel':
                    self.worker.cancel(doc['id'])
                    docs.touch(doc)
                    docs.event('cancel', doc, user, ip)
                    return dict(ok=True, document=docs.summary(docs.get(doc['id'], user), user, True))
                if method == 'POST' and action == 'review':
                    docs.check_version(data, doc, doc, user)
                    pages = self.db.query('SELECT status FROM pages WHERE document_id=?', (doc['id'],))
                    if any(p['status'] != 'done' for p in pages):
                        fail('NOT_READY', '仍有未完成或需要处理的页', 409)
                    if type(data.get('acknowledged_warnings')) is not bool:
                        fail()
                    self.db.execute("UPDATE documents SET review_status='reviewed',reviewed_at=? WHERE id=?", (now(), doc['id']))
                    docs.touch(doc)
                    docs.event('review_confirm', doc, user, ip)
                    return dict(ok=True, document=docs.summary(docs.get(doc['id'], user), user, True))
                if method == 'POST' and action == 'export':
                    if data.get('format') not in ('txt', 'md', 'json', 'fields', 'tables') or type(data.get('masked')) is not bool:
                        fail()
                    self.db.execute('UPDATE documents SET export_count=export_count+1 WHERE id=?', (doc['id'],))
                    docs.event('export', doc, user, ip, detail={'format': data['format'], 'masked': data['masked']})
                    return dict(ok=True)
            if len(parts) == 5 and parts[2] == 'pages' and parts[3].isdigit():
                return self.page_action(method, parts[4], doc, docs.page(doc, parts[3]), data, raw, mime, user, ip)
        fail('NOT_FOUND', '接口不存在', 404)

    def page_action(self, method, action, doc, page, data, raw, mime, user, ip):
        docs = self.documents
        if method == 'PUT' and action == 'image':
            if page['status'] in ('queued', 'recognizing'):
                fail('CONFLICT', '页正在识别，请先取消', 409)
            if page['status'] == 'cancelled':
                fail('CONFLICT', '本页已取消，请先重试再上传', 409)
            path, sha = self.storage.save(raw, mime)
            old_path = page['image_path']
            self.db.execute("UPDATE pages SET image_path=?,image_mime=?,image_bytes=?,image_sha256=?,image_purged_at=NULL,"
                            "status='queued',version=version+1,updated_at=? WHERE id=?", (path, mime, len(raw), sha, now(), page['id']))
            docs.reset_review(doc, user, ip)
            docs.touch(doc)
            docs.event('page_upload', doc, user, ip, page)
            self.worker.enqueue(page['id'])
            if old_path:
                self.storage.delete(old_path)
            return dict(ok=True, page=docs.page_detail(docs.page(doc, page['page_no'])))
        if method == 'PUT' and action == 'text':
            docs.check_version(data, page, doc, user)
            return dict(ok=True, page=docs.save_text(doc, page, data.get('text'), user, ip))
        if method == 'POST' and action == 'restore':
            return dict(ok=True, page=docs.save_text(doc, page, page['model_text'] or '', user, ip, True))
        if method == 'POST' and action == 'retry':
            if page['status'] not in ('failed', 'truncated', 'empty', 'cancelled'):
                fail('CONFLICT', '当前页状态不能重试', 409)
            if not page['image_path'] and not page['image_purged_at']:
                # 契约修订 2：未上传就被取消的页，重试后回到待上传，由前端重新上传图片。
                self.db.execute("UPDATE pages SET status='waiting',error_code=NULL,error_message=NULL,version=version+1,updated_at=? WHERE id=?", (now(), page['id']))
                docs.touch(doc)
                docs.event('retry', doc, user, ip, page)
                return dict(ok=True, page=docs.page_detail(docs.page(doc, page['page_no'])))
            if not page['image_path']:
                fail('IMAGE_PURGED', '原件不可用，请重新上传', 410)
            self.db.execute("UPDATE pages SET status='queued',error_code=NULL,error_message=NULL,version=version+1,updated_at=? WHERE id=?", (now(), page['id']))
            docs.reset_review(doc, user, ip)
            docs.touch(doc)
            docs.event('retry', doc, user, ip, page)
            self.worker.enqueue(page['id'])
            return dict(ok=True, page=docs.page_detail(docs.page(doc, page['page_no'])))
        fail('NOT_FOUND', '接口不存在', 404)

    def history(self, query, user):
        clauses, params = ['d.deleted_at IS NULL'], []
        if user['role'] != 'admin':
            clauses.append('d.user_id=?')
            params.append(user['id'])
        elif query.get('user_id'):
            clauses.append('d.user_id=?')
            params.append(query['user_id'])
        for key in ('category', 'review_status'):
            if query.get(key):
                clauses.append('d.' + key + '=?')
                params.append(query[key])
        if query.get('q'):
            clauses.append('d.name LIKE ?')
            params.append('%' + query['q'] + '%')
        for key, op in [('from', '>='), ('to', '<=')]:
            if query.get(key):
                clauses.append('substr(d.created_at,1,10)' + op + '?')
                params.append(query[key][:10])
        rows = self.db.query('SELECT d.id FROM documents d WHERE ' + ' AND '.join(clauses) + ' ORDER BY d.created_at DESC,d.id DESC', params)
        items = [self.documents.summary(self.documents.get(r['id'], user), user) for r in rows]
        if query.get('recognition'):
            if query['recognition'] not in ('done', 'needs', 'running'):
                fail()
            items = [d for d in items if d['recognition'] == query['recognition']]
        page, size = pagination(query)
        return dict(ok=True, items=items[(page - 1) * size:page * size], total=len(items), page=page, page_size=size)
