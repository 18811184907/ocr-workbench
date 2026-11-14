"""Administrator routes and safe audit CSV serialization."""
import csv
import io
import json
import shutil
from pathlib import Path

from . import audit
from .db import now
from .documents import fail
from .security import public_user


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

    def settings(self):
        values = {r['key']: int(r['value']) for r in self.db.query('SELECT * FROM settings')
                  if r['key'] in ('image_retention_days', 'session_idle_minutes')}
        return dict(values, model=self.config.model, upstream_configured=bool(self.config.api_url),
                    mode='mock' if self.config.mock else 'live')

    def dispatch(self, method, parts, data, query, user, ip):
        if user['role'] != 'admin':
            fail('FORBIDDEN', '需要管理员权限', 403)
        resource = parts[0] if parts else ''
        if resource == 'users':
            if method == 'GET' and len(parts) == 1:
                return dict(
                    ok=True, items=[dict(public_user(u), disabled=bool(u['disabled']), failed_count=u['failed_count'],
                                        locked_until=u['locked_until'], created_at=u['created_at'], last_login_at=u['last_login_at'])
                                    for u in self.db.query('SELECT * FROM users ORDER BY id')])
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
                for key, low, high in [('image_retention_days', 1, 3650), ('session_idle_minutes', 5, 480)]:
                    if key in data:
                        if type(data[key]) is not int or not low <= data[key] <= high:
                            fail()
                        self.db.execute('INSERT OR REPLACE INTO settings(key,value) VALUES(?,?)', (key, str(data[key])))
                if set(data) - {'image_retention_days', 'session_idle_minutes'}:
                    fail()
                self.app.event('settings_update', user, ip)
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
            today = now()[:10]
            def count(sql, args=()):
                return self.db.one(sql, args)['n']
            root = Path(self.config.data_dir)
            images = root / 'images'
            return dict(ok=True, users=count('SELECT COUNT(*) n FROM users'),
                        documents_total=count('SELECT COUNT(*) n FROM documents WHERE deleted_at IS NULL'),
                        documents_today=count('SELECT COUNT(*) n FROM documents WHERE created_at LIKE ?', (today + '%',)),
                        pages_today=count('SELECT COUNT(*) n FROM pages p JOIN documents d ON d.id=p.document_id WHERE d.created_at LIKE ?', (today + '%',)),
                        queue_depth=count("SELECT COUNT(*) n FROM pages WHERE status='queued'"),
                        recognizing=count("SELECT COUNT(*) n FROM pages WHERE status='recognizing'"),
                        failed_today=count("SELECT COUNT(*) n FROM pages WHERE status='failed' AND updated_at LIKE ?", (today + '%',)),
                        disk=dict(db_bytes=(root / 'ocr.db').stat().st_size,
                                  images_bytes=sum(p.stat().st_size for p in images.rglob('*') if p.is_file()),
                                  free_bytes=shutil.disk_usage(str(root)).free),
                        model=dict(mode='mock' if self.config.mock else 'live', model=self.config.model,
                                   upstream_configured=bool(self.config.api_url), last_ok_at=self.app.worker.last_ok_at,
                                   last_error=self.app.worker.last_error))
        fail('NOT_FOUND', '接口不存在', 404)
