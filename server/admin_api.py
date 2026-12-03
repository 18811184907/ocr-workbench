"""Administrator routes and safe audit CSV serialization."""
import csv
import io
import json
import shutil
import threading
from datetime import datetime, timedelta
from pathlib import Path

from . import audit
from .db import now
from .documents import fail
from .security import public_user
from .model_probe import probe_model
from .model_profiles import ModelProfiles, invalid
from .categories import Categories
from .api_clients import ApiClients


def pagination(query):
    try:
        page, size = int(query.get('page', '1')), int(query.get('page_size', '20'))
        if page < 1 or page > 100000 or size < 1:
            raise ValueError()
        return page, min(100, size)
    except (ValueError, TypeError):
        fail()


def audit_filter(query):
    clauses, params = [], []
    for key in ('user_id', 'action', 'document_id'):
        if query.get(key):
            clauses.append(key + '=?')
            params.append(query[key])
    for key, op in [('from', '>='), ('to', '<=')]:
        if query.get(key):
            clauses.append('time' + op + '?')
            params.append(query[key] + ('T23:59:59.999999+23:59' if key == 'to' and len(query[key]) == 10 else ''))
    return (' WHERE ' + ' AND '.join(clauses) if clauses else ''), params


class AdminAPI:
    def __init__(self, app):
        self.app, self.db, self.config = app, app.db, app.config
        self.test_lock = threading.Lock()
        self.models = ModelProfiles(self.config)
        self.categories = Categories(self.config)
        self.clients = ApiClients(self.db)

    def settings(self):
        return dict(items=self.config.items(), upstream_configured=bool(self.config.snapshot().api_url),
                    mode='mock' if self.config.mock else 'live')

    def classification_stats(self, days=30):
        """近 days 天每类：智能自动路由、问答确认、事后被改类别的份数，以及当前待确认数。"""
        cutoff = (datetime.now().astimezone() - timedelta(days=days)).isoformat(timespec='seconds')
        rows = {}
        for row in self.db.query('SELECT category,category_source,COUNT(*) AS n FROM documents '
                                 "WHERE deleted_at IS NULL AND created_at>=? AND category_source IN ('model','answered') "
                                 'GROUP BY category,category_source', (cutoff,)):
            item = rows.setdefault(row['category'], dict(category=row['category'], auto=0, answered=0, corrected=0))
            item['auto' if row['category_source'] == 'model' else 'answered'] += row['n']
        for row in self.db.query("SELECT detail_json FROM audit_log WHERE action='classify_corrected' AND time>=?",
                                 (cutoff,)):
            try:
                name = json.loads(row['detail_json'] or '{}').get('from_category')
            except ValueError:
                continue
            if isinstance(name, str):
                item = rows.setdefault(name, dict(category=name, auto=0, answered=0, corrected=0))
                item['corrected'] += 1
        awaiting = self.db.one("SELECT COUNT(*) AS n FROM documents WHERE deleted_at IS NULL "
                               "AND category_status='awaiting'")['n']
        items = sorted(rows.values(), key=lambda r: (-(r['auto'] + r['answered']), r['category']))
        return dict(days=days, awaiting=awaiting, items=items)

    def dispatch(self, method, parts, data, query, user, ip):
        if user['role'] != 'admin':
            fail('FORBIDDEN', '需要管理员权限', 403)
        resource = parts[0] if parts else ''
        if resource == 'api-clients':
            if parts == ['api-clients']:
                if method == 'GET':
                    return self.clients.listing()
                if method == 'POST':
                    return self.clients.save(data, actor=user, ip=ip)
            if len(parts) >= 2 and parts[1].isdigit():
                client_id = int(parts[1])
                if len(parts) == 2 and method == 'PUT':
                    return self.clients.save(data, client_id, user, ip)
                if parts[2:] == ['rotate'] and method == 'POST':
                    return self.clients.rotate(client_id, user, ip)
        if resource == 'categories':
            if parts == ['categories']:
                if method == 'GET':
                    return self.categories.listing()
                if method == 'POST':
                    return self.categories.save(data, actor=user, ip=ip)
            if len(parts) == 2 and parts[1].isdigit():
                if method == 'PUT':
                    return self.categories.save(data, int(parts[1]), user, ip)
                if method == 'DELETE':
                    return self.categories.delete(int(parts[1]), user, ip)
        if resource == 'models':
            if parts == ['models']:
                if method == 'GET':
                    return self.models.listing()
                if method == 'POST':
                    return self.models.save(data, actor=user, ip=ip)
            if parts == ['models', 'active'] and method == 'PUT':
                if set(data) != {'id'}:
                    invalid('id')
                return self.models.activate(data['id'], user, ip)
            if parts == ['models', 'test'] and method == 'POST':
                if not self.test_lock.acquire(False):
                    fail('BUSY', '已有模型连接测试正在进行', 429)
                try:
                    if set(data) - {'id', 'values'}:
                        invalid('values')
                    if 'id' in data and (type(data['id']) is not int or data['id'] < 0):
                        invalid('id')
                    config = self.models.preview(data.get('id'), data.get('values', {}))
                    result = probe_model(config)
                    detail = {k: result[k] for k in ('passed', 'code', 'http_status') if k in result}
                    detail['id'] = data.get('id')
                    self.app.event('model_test', user, ip, detail)
                    return dict(ok=True, result=result)
                finally:
                    self.test_lock.release()
            if len(parts) == 2 and parts[1].isdigit():
                if method == 'PUT':
                    return self.models.save(data, int(parts[1]), user, ip)
                if method == 'DELETE':
                    return self.models.delete(int(parts[1]), user, ip)
        if parts == ['settings', 'test-model'] and method == 'POST':
            if not self.test_lock.acquire(False):
                fail('BUSY', '已有模型连接测试正在进行', 429)
            try:
                if set(data) - {'values'}:
                    fail()
                config = self.config.preview(data.get('values', {}))
                result = probe_model(config)
                self.app.event('settings_test_model', user, ip,
                               {k: result[k] for k in ('passed', 'code') if k in result})
                return dict(ok=True, result=result)
            finally:
                self.test_lock.release()
        if resource == 'users':
            if method == 'GET' and len(parts) == 1:
                return dict(
                    ok=True, items=[dict(public_user(u), disabled=bool(u['disabled']), failed_count=u['failed_count'],
                                        locked_until=u['locked_until'], created_at=u['created_at'], last_login_at=u['last_login_at'])
                                    for u in self.db.query("SELECT * FROM users WHERE kind='person' ORDER BY id")])
            if method == 'POST' and len(parts) == 1:
                for key in ('username', 'display_name', 'role'):
                    if not isinstance(data.get(key), str):
                        fail()
                created, temporary = self.app.security.create_user(data['username'], data['display_name'], data['role'], actor=user, ip=ip)
                return dict(ok=True, user=public_user(created), temporary_password=temporary)
            if len(parts) >= 2 and parts[1].isdigit():
                user_id = int(parts[1])
                if method == 'PUT' and len(parts) == 2:
                    changed = self.app.security.update_user(user_id, data, actor=user, ip=ip)
                    return dict(ok=True, user=public_user(changed))
                if method == 'POST' and parts[2:] == ['reset-password']:
                    temporary = self.app.security.reset_password(user_id, actor=user, ip=ip)
                    return dict(ok=True, temporary_password=temporary)
        if parts == ['settings']:
            if method == 'PUT':
                if 'values' in data or 'reset' in data:
                    if set(data) - {'values', 'reset'}:
                        fail()
                    values, reset = data.get('values', {}), data.get('reset', [])
                else:
                    values, reset = data, []
                self.config.update(values, reset, user, ip)
            if method in ('GET', 'PUT'):
                return dict(ok=True, settings=self.settings())
        if resource == 'audit' and method == 'GET' and len(parts) <= 2:
            where, params = audit_filter(query)
            if parts == ['audit', 'export']:
                rows = self.db.query('SELECT * FROM audit_log' + where + ' ORDER BY id DESC', params)
                fields = ['id', 'time', 'user_id', 'username', 'ip', 'action', 'batch_id', 'document_id', 'page_no', 'detail_json']
                output = io.StringIO(newline='')
                writer = csv.writer(output)
                writer.writerow(fields)
                for row in rows:
                    values = []
                    for key in fields:
                        value = '' if row[key] is None else str(row[key])
                        if value.lstrip().startswith(('=', '+', '-', '@', '\t', '\r', '\n')):
                            value = "'" + value
                        values.append(value)
                    writer.writerow(values)
                self.app.event('export', user, ip, {'kind': 'audit', 'count': len(rows)})
                return (200, ('\ufeff' + output.getvalue()).encode('utf-8'), 'text/csv; charset=utf-8')
            if parts == ['audit']:
                page, size = pagination(query)
                total = self.db.one('SELECT COUNT(*) AS n FROM audit_log' + where, params)['n']
                rows = self.db.query('SELECT * FROM audit_log' + where + ' ORDER BY id DESC LIMIT ? OFFSET ?',
                                     params + [size, (page - 1) * size])
                return dict(ok=True, items=rows, total=total, page=page, page_size=size)
        if parts == ['stats'] and method == 'GET':
            active = self.config.snapshot()
            today = now()[:10]
            def count(sql, args=()):
                return self.db.one(sql, args)['n']
            root = Path(self.config.data_dir)
            images = root / 'images'
            return dict(ok=True, users=count("SELECT COUNT(*) n FROM users WHERE kind='person'"),
                        documents_total=count('SELECT COUNT(*) n FROM documents WHERE deleted_at IS NULL'),
                        documents_today=count('SELECT COUNT(*) n FROM documents WHERE created_at LIKE ?', (today + '%',)),
                        pages_today=count('SELECT COUNT(*) n FROM pages p JOIN documents d ON d.id=p.document_id WHERE d.created_at LIKE ?', (today + '%',)),
                        queue_depth=count("SELECT COUNT(*) n FROM pages WHERE status='queued'"),
                        recognizing=count("SELECT COUNT(*) n FROM pages WHERE status='recognizing'"),
                        failed_today=count("SELECT COUNT(*) n FROM pages WHERE status='failed' AND updated_at LIKE ?", (today + '%',)),
                        disk=dict(db_bytes=self.db.size_bytes(),
                                  images_bytes=sum(p.stat().st_size for p in images.rglob('*') if p.is_file()),
                                  free_bytes=shutil.disk_usage(str(root)).free),
                        classification=self.classification_stats(),
                        pdf=self.app.pdf.status() if hasattr(self.app, 'pdf') else None,
                        model=dict(mode='mock' if self.config.mock else 'live', model=active.model,
                                   active_id=active.active_model_id, name=active.model_name,
                                   protocol=active.protocol, external=active.external,
                                   upstream_configured=bool(active.api_url), last_ok_at=self.app.worker.last_ok_at,
                                   last_error=self.app.worker.last_error))
        fail('NOT_FOUND', '接口不存在', 404)
