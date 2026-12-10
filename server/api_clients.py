"""Administrative API keys, request limits and daily usage."""
from collections import deque
from datetime import date, datetime, timedelta
import hashlib
import hmac
import ipaddress
import math
import re
import secrets
import threading
import time

from . import audit
from .db import IntegrityError, now
from .config import MAX_CONCURRENCY
from .ocr_client import ServiceError


LIMITS = dict(rate_per_minute=(1, 6000), daily_pages=(1, 1000000), max_inflight_pages=(0, MAX_CONCURRENCY))
DEFAULTS = dict(name='', allowed_ips='', rate_per_minute=60, daily_pages=2000, max_inflight_pages=0,
                expires_at=None, enabled=True, note='')


def invalid(field):
    raise ServiceError('BAD_REQUEST', '调用方参数无效', 400, details={'field': field})


def expiry(value):
    if len(value) == 10:
        # A date is valid through the end of the specified local calendar day.
        return datetime.combine(date.fromisoformat(value) + timedelta(days=1), datetime.min.time()).astimezone()
    return datetime.fromisoformat(value.replace('Z', '+00:00')).astimezone()


def networks(value):
    return [ipaddress.ip_network(part.strip(), strict=False)
            for part in re.split(r'[,\n]', value) if part.strip()]


def validate(values):
    for field, limit in [('name', 50), ('allowed_ips', 16000), ('note', 16000)]:
        if not isinstance(values[field], str) or len(values[field].strip()) > limit:
            invalid(field)
        values[field] = values[field].strip()
    if not values['name'] or any(ord(c) < 32 for c in values['name']):
        invalid('name')
    try:
        ranges = networks(values['allowed_ips'])
        if values['allowed_ips'] and not ranges:
            invalid('allowed_ips')
    except ValueError:
        invalid('allowed_ips')
    for field, (minimum, maximum) in LIMITS.items():
        if type(values[field]) is not int or not minimum <= values[field] <= maximum:
            invalid(field)
    if type(values['enabled']) is not bool:
        invalid('enabled')
    if values['expires_at'] is not None:
        value = values['expires_at']
        if not isinstance(value, str) or not 10 <= len(value) <= 40:
            invalid('expires_at')
        try:
            expiry(value)
        except (ValueError, OverflowError, OSError):
            invalid('expires_at')


def digest(key):
    return hashlib.sha256(key.encode('ascii')).hexdigest()


def new_key(key_id):
    return 'ocrk_' + key_id + '_' + secrets.token_urlsafe(32)


def limited(seconds):
    error = ServiceError('RATE_LIMITED', '已超过调用额度', 429, True)
    error.retry_after = max(1, math.ceil(seconds))
    return error


def record_usage(db, client_id, day, requests, pages, failures, page_limit=None):
    suffix = ' FOR UPDATE' if db.backend == 'mysql' else ''
    with db.transaction():
        # Serialize the first insert as well as updates when more than one process is serving.
        db.one('SELECT id FROM api_clients WHERE id=?' + suffix, (client_id,))
        previous = db.one('SELECT requests,pages,failures FROM api_usage WHERE client_id=? AND day=?' + suffix,
                          (client_id, day)) or dict(requests=0, pages=0, failures=0)
        total = previous['pages'] + pages
        if page_limit is not None and total > page_limit:
            midnight = datetime.combine(date.today() + timedelta(days=1), datetime.min.time()).astimezone()
            raise limited(midnight.timestamp() - time.time())
        db.upsert('api_usage', ('client_id', 'day', 'requests', 'pages', 'failures'),
                  (client_id, day, previous['requests'] + requests, total, previous['failures'] + failures),
                  ('client_id', 'day'))
        if requests:
            db.execute('UPDATE api_clients SET last_used_at=? WHERE id=?', (now(), client_id))


def add_usage(db, client_id, requests=0, pages=0, failures=0, day=None):
    record_usage(db, client_id, day or now()[:10], requests, pages, failures)


def charge_pages(db, client, page_count):
    record_usage(db, client['id'], now()[:10], 0, page_count, 0, client['daily_pages'])


class ApiClients:
    def __init__(self, db):
        self.db = db
        self.lock = threading.Lock()
        self.windows = {}

    def listing(self, client_id=None):
        fields = ('id', 'key_id', 'created_at', 'updated_at', 'last_used_at') + tuple(DEFAULTS)
        sql = ('SELECT ' + ','.join('c.' + name for name in fields)
               + ',COALESCE(u.requests,0) AS requests,COALESCE(u.pages,0) AS pages,COALESCE(u.failures,0) AS failures '
               'FROM api_clients c LEFT JOIN api_usage u ON u.client_id=c.id AND u.day=?')
        args = [now()[:10]]
        if client_id is not None:
            sql += ' WHERE c.id=?'
            args.append(client_id)
        items = self.db.query(sql + ' ORDER BY c.id', args)
        for item in items:
            item['enabled'] = bool(item['enabled'])
        return dict(ok=True, items=items)

    def get_for_edit(self, client_id):
        suffix = ' FOR UPDATE' if self.db.backend == 'mysql' else ''
        row = self.db.one('SELECT * FROM api_clients WHERE id=?' + suffix, (client_id,))
        if not row:
            raise ServiceError('NOT_FOUND', '调用方不存在', 404)
        return row

    def save(self, data, client_id=None, actor=None, ip=''):
        if not isinstance(data, dict) or set(data) - DEFAULTS.keys():
            invalid('fields')
        key, stamp = None, now()
        with self.db.transaction():
            existing = self.get_for_edit(client_id) if client_id is not None else None
            values = {k: existing[k] if existing else v for k, v in DEFAULTS.items()}
            values['enabled'] = bool(values['enabled'])
            values.update(data)
            validate(values)
            try:
                if existing:
                    self.db.execute('UPDATE api_clients SET ' + ','.join(k + '=?' for k in values) +
                                    ',updated_at=? WHERE id=?', list(values.values()) + [stamp, client_id])
                    self.db.execute('UPDATE users SET display_name=? WHERE id=?',
                                    ('接口：' + values['name'], existing['user_id']))
                else:
                    key_id = secrets.token_hex(4)
                    while self.db.one('SELECT id FROM users WHERE username=?', ('api-' + key_id,)):
                        key_id = secrets.token_hex(4)
                    key = new_key(key_id)
                    owner = self.db.execute("INSERT INTO users(username,display_name,role,kind,password_hash,"
                                            "created_at) VALUES(?,?,'operator','service','!',?)",
                                            ('api-' + key_id, '接口：' + values['name'], stamp)).lastrowid
                    values.update(key_id=key_id, key_hash=digest(key), user_id=owner, created_at=stamp, updated_at=stamp)
                    client_id = self.db.execute('INSERT INTO api_clients(' + ','.join(values) + ') VALUES(' +
                                                ','.join('?' for _ in values) + ')', list(values.values())).lastrowid
            except IntegrityError:
                raise ServiceError('DUPLICATE_NAME', '调用方名称已存在', 409)
            audit.write(self.db, 'api_client_update' if existing else 'api_client_create', actor, ip,
                        detail=dict(id=client_id, fields=sorted(data)))
            result = dict(ok=True, item=self.listing(client_id)['items'][0])
            if key:
                result['api_key'] = key
            return result

    def rotate(self, client_id, actor=None, ip=''):
        with self.db.transaction():
            current = self.get_for_edit(client_id)
            key = new_key(current['key_id'])
            until = (datetime.now().astimezone() + timedelta(hours=24)).isoformat(timespec='seconds')
            self.db.execute('UPDATE api_clients SET prev_key_hash=key_hash,prev_key_expires_at=?,'
                            'key_hash=?,updated_at=? WHERE id=?', (until, digest(key), now(), client_id))
            audit.write(self.db, 'api_key_rotate', actor, ip, detail=dict(id=client_id))
            return dict(ok=True, item=self.listing(client_id)['items'][0], api_key=key)

    def authenticate(self, authorization):
        match = re.fullmatch(r'(?i:Bearer) (ocrk_([0-9a-f]{8})_[a-zA-Z0-9_-]{43})', authorization or '')
        client = self.db.one('SELECT * FROM api_clients WHERE key_id=?', (match[2],)) if match else None
        error = ServiceError('API_KEY_INVALID', '接口密钥无效', 401)
        if client:
            current = datetime.now().astimezone()
            hashed = digest(match[1])
            active_key = hmac.compare_digest(hashed, client['key_hash'])
            old_key = hmac.compare_digest(hashed, client['prev_key_hash'] or '')
            if active_key or old_key:
                error.attributed_client = dict(id=client['id'], name=client['name'])
                valid_key = active_key or expiry(client['prev_key_expires_at']) > current
                if client['enabled'] and valid_key and (not client['expires_at'] or expiry(client['expires_at']) > current):
                    return {k: v for k, v in client.items() if k not in ('key_hash', 'prev_key_hash')}
        raise error

    def authorize(self, client, ip):
        if client['allowed_ips']:
            try:
                address = ipaddress.ip_address(ip)
                allowed = any(address in network for network in networks(client['allowed_ips']))
            except ValueError:
                allowed = False
            if not allowed:
                raise ServiceError('IP_NOT_ALLOWED', '来源 IP 未获准访问', 403)
        with self.lock:
            stamp = time.monotonic()
            window = self.windows.setdefault(client['id'], deque())
            while window and window[0] <= stamp - 60:
                window.popleft()
            limit = client['rate_per_minute']
            if len(window) >= limit:
                raise limited(window[-limit] + 60 - stamp)
            window.append(stamp)
