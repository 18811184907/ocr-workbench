"""Password policy, account lockouts, and hashed session tokens."""
from datetime import datetime, timedelta
import hashlib
import hmac
import ipaddress
import math
import secrets
import string
import threading
import time
from collections import deque
if __package__:
    from .db import now, IntegrityError
    from .ocr_client import ServiceError
    from . import audit
else:
    from db import now, IntegrityError
    from ocr_client import ServiceError
    import audit

SESSION_TOUCH_SECONDS = 60


def hash_password(password):
    salt = secrets.token_bytes(16)
    result = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt, 200000)
    return 'pbkdf2_sha256$200000${}${}'.format(salt.hex(), result.hex())


def verify_password(password, encoded):
    try:
        algorithm, rounds, salt, digest = encoded.split('$')
        if algorithm != 'pbkdf2_sha256' or int(rounds) != 200000:
            return False
        if len(bytes.fromhex(salt)) != 16 or len(bytes.fromhex(digest)) != 32:
            return False
        candidate = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), bytes.fromhex(salt), int(rounds))
        return hmac.compare_digest(candidate.hex(), digest)
    except (ValueError, TypeError, AttributeError):
        return False


def validate_password(username, password, config=None):
    minimum = getattr(config, 'password_min_length', 8)
    mix = getattr(config, 'password_require_mix', True)
    if (not isinstance(password, str) or not minimum <= len(password) <= 1024
            or mix and (not any(c.isalpha() for c in password) or not any(c.isdigit() for c in password))
            or password.casefold() == username.casefold()):
        raise ServiceError('BAD_REQUEST', '密码不符合当前长度或字符策略，且不能与用户名相同', 400)


def temporary_password(config=None):
    alphabet = string.ascii_letters + string.digits
    # Guarantee both classes rather than probabilistically generating a valid password.
    password = [secrets.choice(string.ascii_letters), secrets.choice(string.digits)]
    password.extend(secrets.choice(alphabet) for _ in range(max(12, getattr(config, 'password_min_length', 8)) - 2))
    secrets.SystemRandom().shuffle(password)
    return ''.join(password)


def public_user(user):
    return {key: bool(user[key]) if key == 'must_change_password' else user[key]
            for key in ('id', 'username', 'display_name', 'role', 'must_change_password')}


def token_hash(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


class Security:
    def __init__(self, db, config):
        if not hasattr(config, 'snapshot'):
            if __package__:
                from .runtime_settings import RuntimeSettings
            else:
                from runtime_settings import RuntimeSettings
            config = RuntimeSettings(db, config)
        self.db, self.config = db, config
        # Equal-work verification for unknown accounts, without persisting a dummy user.
        self._dummy = hash_password(secrets.token_hex(16))
        self._attempt_lock = threading.Lock()
        self._failed_ips = {}
        self._next_ip_cleanup = 0

    def create_user(self, username, display_name, role, password=None, must_change=True,
                    actor=None, ip=''):
        if (not isinstance(username, str) or not username.strip() or len(username) > 128
                or any(ord(c) < 33 for c in username)
                or not isinstance(display_name, str) or not display_name.strip()
                or len(display_name) > 256 or role not in ('operator', 'admin')):
            raise ServiceError('BAD_REQUEST', '账号、姓名或角色无效', 400)
        password = password if password is not None else temporary_password(self.config)
        validate_password(username, password, self.config)
        encoded = hash_password(password)
        try:
            with self.db.transaction():
                cursor = self.db.execute('''INSERT INTO users(username,display_name,role,password_hash,
                    must_change_password,created_at) VALUES (?,?,?,?,?,?)''',
                    (username, display_name, role, encoded, int(must_change), now()))
                user = self.db.one('SELECT * FROM users WHERE id=?', (cursor.lastrowid,))
                audit.write(self.db, 'user_create', actor, ip, detail={'user_id': user['id']})
        except IntegrityError as exc:
            raise ServiceError('CONFLICT', '用户名已存在', 409) from exc
        return public_user(user), password

    @staticmethod
    def _locked(user):
        until = datetime.fromisoformat(user['locked_until']) if user and user['locked_until'] else None
        current = datetime.now().astimezone()
        if until and until > current:
            minutes = max(1, math.ceil((until - current).total_seconds() / 60))
            return ServiceError('LOCKED', '账号已锁定，剩余{}分钟'.format(minutes), 423)
        return None

    @staticmethod
    def _ip_bucket(ip):
        try:
            address = ipaddress.ip_address(ip)
            return str(ipaddress.ip_network(str(address) + '/64', strict=False)) if address.version == 6 else str(address)
        except ValueError:
            return ip

    def _reserve_login(self, ip):
        address = self._ip_bucket(ip)
        with self._attempt_lock:
            stamp = time.monotonic()
            cutoff = stamp - 60
            if stamp >= self._next_ip_cleanup:
                for key in list(self._failed_ips):
                    bucket = self._failed_ips[key]
                    while bucket and bucket[0][0] <= cutoff:
                        bucket.popleft()
                    if not bucket:
                        del self._failed_ips[key]
                self._next_ip_cleanup = stamp + 60
            bucket = self._failed_ips.setdefault(address, deque())
            while bucket and bucket[0][0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= 20:
                raise ServiceError('TOO_MANY_ATTEMPTS', '登录失败次数过多，请一分钟后重试', 429)
            reservation = (stamp, object())
            bucket.append(reservation)
            return address, reservation

    def _release_login(self, reservation):
        address, entry = reservation
        with self._attempt_lock:
            bucket = self._failed_ips.get(address)
            if bucket and entry in bucket:
                bucket.remove(entry)
                if not bucket:
                    del self._failed_ips[address]

    def _password_failure(self, user):
        if user and not user['disabled']:
            count = (0 if user['locked_until'] else user['failed_count']) + 1
            until = (datetime.now().astimezone() + timedelta(minutes=15)).isoformat(timespec='seconds') if count >= 5 else None
            self.db.execute('UPDATE users SET failed_count=?,locked_until=? WHERE id=?',
                            (count, until, user['id']))
            if count >= 5:
                return ServiceError('LOCKED', '账号已锁定，剩余15分钟', 423)
        return ServiceError('BAD_CREDENTIALS', '用户名或密码错误', 401)

    def login(self, username, password, ip='', user_agent=''):
        reservation = self._reserve_login(ip)
        if not isinstance(username, str) or not isinstance(password, str) or len(password) > 1024:
            raise ServiceError('BAD_CREDENTIALS', '用户名或密码错误', 401)
        snapshot = self.db.one("SELECT * FROM users WHERE username=? AND kind='person'", (username,))
        # PBKDF2 never runs under the connection/write lock, including locked users.
        valid = verify_password(password, snapshot['password_hash']
                                if snapshot and not self._locked(snapshot) else self._dummy)
        failure, result = None, None
        with self.db.transaction():
            user = self.db.one("SELECT * FROM users WHERE username=? AND kind='person'", (username,))
            failure = self._locked(user)
            if not failure and (not valid or not user or user['disabled'] or not snapshot
                                or user['password_hash'] != snapshot['password_hash']):
                failure = self._password_failure(user)
            if not failure:
                stamp, token = now(), secrets.token_hex(32)
                self.db.execute('UPDATE users SET failed_count=0,locked_until=NULL,last_login_at=? WHERE id=?',
                                (stamp, user['id']))
                self.db.execute('INSERT INTO sessions(token_hash,user_id,created_at,last_seen,ip,user_agent) '
                                'VALUES (?,?,?,?,?,?)',
                                (token_hash(token), user['id'], stamp, stamp, ip, user_agent[:512]))
                audit.write(self.db, 'login', user, ip)
                result = token, public_user(user)
            else:
                audit.write(self.db, 'login_failed', user, ip)
        if failure:
            raise failure
        self._release_login(reservation)
        return result

    def authenticate(self, token):
        if not isinstance(token, str) or not token or len(token) > 256:
            raise ServiceError('UNAUTHORIZED', '请登录后操作', 401)
        expired = False
        user = None
        # 只读校验，最近访问时间至少隔 SESSION_TOUCH_SECONDS 才写一次：2026-12-10 百人压测中
        # 每个请求都开写事务，数据库写入排队是高峰变慢的主因；空闲超时以分钟计，这点误差可忽略。
        with self.db.lock:
            digest = token_hash(token)
            session = self.db.one('SELECT * FROM sessions WHERE token_hash=?', (digest,))
            if session:
                user = self.db.one('SELECT * FROM users WHERE id=?', (session['user_id'],))
                minutes = self.config.session_idle_minutes
                current = datetime.now().astimezone()
                idle = current - datetime.fromisoformat(session['last_seen'])
                expired = (not user or user['disabled'] or idle >= timedelta(minutes=minutes) or
                           current - datetime.fromisoformat(session['created_at']) >= timedelta(hours=12))
                if expired:
                    with self.db.transaction():
                        self.db.execute('DELETE FROM sessions WHERE token_hash=?', (digest,))
                elif idle >= timedelta(seconds=SESSION_TOUCH_SECONDS):
                    with self.db.transaction():
                        self.db.execute('UPDATE sessions SET last_seen=? WHERE token_hash=?', (now(), digest))
        if not user or expired:
            raise ServiceError('UNAUTHORIZED', '请重新登录', 401)
        return public_user(user)

    def logout(self, token):
        with self.db.transaction():
            session = self.db.one('SELECT * FROM sessions WHERE token_hash=?', (token_hash(token),))
            if session:
                user = self.db.one('SELECT * FROM users WHERE id=?', (session['user_id'],))
                self.db.execute('DELETE FROM sessions WHERE token_hash=?', (token_hash(token),))
                audit.write(self.db, 'logout', user, session['ip'])

    def change_password(self, user, token, old, new, ip=''):
        validate_password(user['username'], new, self.config)
        if not isinstance(old, str) or len(old) > 1024:
            raise ServiceError('BAD_REQUEST', '原密码无效', 400)
        if old == new:
            raise ServiceError('BAD_REQUEST', '新密码不能与原密码相同', 400)
        snapshot = self.db.one('SELECT * FROM users WHERE id=?', (user['id'],))
        valid = verify_password(old, snapshot['password_hash']
                                if snapshot and not self._locked(snapshot) else self._dummy)
        encoded = hash_password(new) if valid else None
        failure = None
        with self.db.transaction():
            stored = self.db.one('SELECT * FROM users WHERE id=?', (user['id'],))
            failure = self._locked(stored)
            if not failure and (not valid or not stored or stored['disabled'] or not snapshot
                                or stored['password_hash'] != snapshot['password_hash']):
                failure = self._password_failure(stored)
            if not failure:
                self.db.execute('UPDATE users SET password_hash=?,must_change_password=0,failed_count=0,locked_until=NULL WHERE id=?',
                                (encoded, user['id']))
                self.db.execute('DELETE FROM sessions WHERE user_id=? AND token_hash<>?',
                                (user['id'], token_hash(token)))
                audit.write(self.db, 'password_change', stored, ip)
            else:
                audit.write(self.db, 'login_failed', stored, ip)
        if failure:
            raise failure

    def reset_password(self, user_id, actor=None, ip=''):
        password = temporary_password(self.config)
        encoded = hash_password(password)
        with self.db.transaction():
            user = self.db.one("SELECT * FROM users WHERE id=? AND kind='person'", (user_id,))
            if not user:
                raise ServiceError('NOT_FOUND', '账号不存在', 404)
            validate_password(user['username'], password, self.config)
            self.db.execute('''UPDATE users SET password_hash=?,must_change_password=1,
                            failed_count=0,locked_until=NULL WHERE id=?''',
                            (encoded, user_id))
            self.db.execute('DELETE FROM sessions WHERE user_id=?', (user_id,))
            audit.write(self.db, 'password_reset', actor, ip, detail={'user_id': user_id})
        return password

    def update_user(self, user_id, values, actor=None, ip=''):
        if not isinstance(values, dict) or set(values) - {'display_name', 'role', 'disabled'}:
            raise ServiceError('BAD_REQUEST', '账号修改字段无效', 400)
        with self.db.transaction():
            user = self.db.one("SELECT * FROM users WHERE id=? AND kind='person'", (user_id,))
            if not user:
                raise ServiceError('NOT_FOUND', '账号不存在', 404)
            display = values.get('display_name', user['display_name'])
            role = values.get('role', user['role'])
            disabled = values.get('disabled', bool(user['disabled']))
            if (not isinstance(display, str) or not display.strip() or len(display) > 256
                    or role not in ('operator', 'admin') or type(disabled) is not bool):
                raise ServiceError('BAD_REQUEST', '账号修改内容无效', 400)
            if user['role'] == 'admin' and not user['disabled'] and (disabled or role != 'admin'):
                count = self.db.one("SELECT COUNT(*) AS n FROM users WHERE role='admin' AND kind='person' AND disabled=0")['n']
                if count <= 1:
                    raise ServiceError('LAST_ADMIN', '不能停用最后一个启用的管理员或修改其管理员角色', 409)
            self.db.execute('UPDATE users SET display_name=?,role=?,disabled=? WHERE id=?',
                            (display, role, int(disabled), user_id))
            if disabled or role != user['role']:
                self.db.execute('DELETE FROM sessions WHERE user_id=?', (user_id,))
            audit.write(self.db, 'user_update', actor, ip,
                        detail={'user_id': user_id, 'fields': sorted(values)})
            return public_user(self.db.one("SELECT * FROM users WHERE id=? AND kind='person'", (user_id,)))
