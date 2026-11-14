"""Password policy, account lockouts, and hashed session tokens."""
from datetime import datetime, timedelta
import hashlib
import hmac
import math
import secrets
import sqlite3
import string
if __package__:
    from .db import now
    from .ocr_client import ServiceError
    from . import audit
else:
    from db import now
    from ocr_client import ServiceError
    import audit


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


def validate_password(username, password):
    if (not isinstance(password, str) or not 8 <= len(password) <= 1024
            or not any(c.isalpha() for c in password)
            or not any(c.isdigit() for c in password) or password.casefold() == username.casefold()):
        raise ServiceError('BAD_REQUEST', '密码至少8位，包含字母和数字，且不能与用户名相同', 400)


def temporary_password():
    alphabet = string.ascii_letters + string.digits
    # Guarantee both classes rather than probabilistically generating a valid password.
    password = [secrets.choice(string.ascii_letters), secrets.choice(string.digits)]
    password.extend(secrets.choice(alphabet) for _ in range(10))
    secrets.SystemRandom().shuffle(password)
    return ''.join(password)


def public_user(user):
    return {key: bool(user[key]) if key == 'must_change_password' else user[key]
            for key in ('id', 'username', 'display_name', 'role', 'must_change_password')}


def token_hash(token):
    return hashlib.sha256(token.encode('utf-8')).hexdigest()


class Security:
    def __init__(self, db, config):
        self.db, self.config = db, config
        # Equal-work verification for unknown accounts, without persisting a dummy user.
        self._dummy = hash_password(secrets.token_hex(16))

    def create_user(self, username, display_name, role, password=None, must_change=True,
                    actor=None, ip=''):
        if (not isinstance(username, str) or not username.strip() or len(username) > 128
                or any(ord(c) < 33 for c in username)
                or not isinstance(display_name, str) or not display_name.strip()
                or len(display_name) > 256 or role not in ('operator', 'admin')):
            raise ServiceError('BAD_REQUEST', '账号、姓名或角色无效', 400)
        password = password if password is not None else temporary_password()
        validate_password(username, password)
        encoded = hash_password(password)
        try:
            with self.db.transaction():
                cursor = self.db.execute('''INSERT INTO users(username,display_name,role,password_hash,
                    must_change_password,created_at) VALUES (?,?,?,?,?,?)''',
                    (username, display_name, role, encoded, int(must_change), now()))
                user = self.db.one('SELECT * FROM users WHERE id=?', (cursor.lastrowid,))
                audit.write(self.db, 'user_create', actor, ip, detail={'user_id': user['id']})
        except sqlite3.IntegrityError as exc:
            raise ServiceError('CONFLICT', '用户名已存在', 409) from exc
        return public_user(user), password

    def login(self, username, password, ip='', user_agent=''):
        if not isinstance(username, str) or not isinstance(password, str) or len(password) > 1024:
            raise ServiceError('BAD_CREDENTIALS', '用户名或密码错误', 401)
        failure = None
        result = None
        with self.db.transaction():
            user = self.db.one('SELECT * FROM users WHERE username=?', (username,))
            current = datetime.now().astimezone()
            locked = datetime.fromisoformat(user['locked_until']) if user and user['locked_until'] else None
            if locked and locked > current:
                minutes = max(1, math.ceil((locked - current).total_seconds() / 60))
                failure = ServiceError('LOCKED', '账号已锁定，剩余{}分钟'.format(minutes), 423)
            elif not verify_password(password, user['password_hash'] if user else self._dummy) or (user and user['disabled']):
                if user and not user['disabled']:
                    count = (0 if locked else user['failed_count']) + 1
                    until = (current + timedelta(minutes=15)).isoformat(timespec='seconds') if count >= 5 else None
                    self.db.execute('UPDATE users SET failed_count=?,locked_until=? WHERE id=?',
                                    (count, until, user['id']))
                    if count >= 5:
                        failure = ServiceError('LOCKED', '账号已锁定，剩余15分钟', 423)
                failure = failure or ServiceError('BAD_CREDENTIALS', '用户名或密码错误', 401)
            else:
                stamp = now()
                token = secrets.token_hex(32)
                self.db.execute('UPDATE users SET failed_count=0,locked_until=NULL,last_login_at=? WHERE id=?',
                                (stamp, user['id']))
                self.db.execute('''INSERT INTO sessions(token_hash,user_id,created_at,last_seen,ip,user_agent)
                                VALUES (?,?,?,?,?,?)''',
                                (token_hash(token), user['id'], stamp, stamp, ip, user_agent[:512]))
                audit.write(self.db, 'login', user, ip)
                result = token, public_user(user)
            if failure:
                audit.write(self.db, 'login_failed', user, ip)
        # Failed-attempt updates must commit before an error leaves the transaction.
        if failure:
            raise failure
        return result

    def authenticate(self, token):
        if not isinstance(token, str) or not token or len(token) > 256:
            raise ServiceError('UNAUTHORIZED', '请登录后操作', 401)
        expired = False
        user = None
        with self.db.transaction():
            digest = token_hash(token)
            session = self.db.one('SELECT * FROM sessions WHERE token_hash=?', (digest,))
            if session:
                user = self.db.one('SELECT * FROM users WHERE id=?', (session['user_id'],))
                setting = self.db.one('SELECT value FROM settings WHERE key=?', ('session_idle_minutes',))
                minutes = int(setting['value']) if setting else getattr(self.config, 'session_idle_minutes', 30)
                current = datetime.now().astimezone()
                expired = (not user or user['disabled'] or
                           current - datetime.fromisoformat(session['last_seen']) >= timedelta(minutes=minutes) or
                           current - datetime.fromisoformat(session['created_at']) >= timedelta(hours=12))
                if expired:
                    self.db.execute('DELETE FROM sessions WHERE token_hash=?', (digest,))
                else:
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
        validate_password(user['username'], new)
        with self.db.transaction():
            stored = self.db.one('SELECT * FROM users WHERE id=?', (user['id'],))
            if not verify_password(old, stored['password_hash']):
                raise ServiceError('BAD_CREDENTIALS', '原密码错误', 401)
            self.db.execute('UPDATE users SET password_hash=?,must_change_password=0 WHERE id=?',
                            (hash_password(new), user['id']))
            self.db.execute('DELETE FROM sessions WHERE user_id=? AND token_hash<>?',
                            (user['id'], token_hash(token)))
            audit.write(self.db, 'password_change', stored, ip)

    def reset_password(self, user_id, actor=None, ip=''):
        password = temporary_password()
        with self.db.transaction():
            user = self.db.one('SELECT * FROM users WHERE id=?', (user_id,))
            if not user:
                raise ServiceError('NOT_FOUND', '账号不存在', 404)
            self.db.execute('''UPDATE users SET password_hash=?,must_change_password=1,
                            failed_count=0,locked_until=NULL WHERE id=?''',
                            (hash_password(password), user_id))
            self.db.execute('DELETE FROM sessions WHERE user_id=?', (user_id,))
            audit.write(self.db, 'password_reset', actor, ip, detail={'user_id': user_id})
        return password

    def update_user(self, user_id, values, actor=None, ip=''):
        if not isinstance(values, dict) or set(values) - {'display_name', 'role', 'disabled'}:
            raise ServiceError('BAD_REQUEST', '账号修改字段无效', 400)
        with self.db.transaction():
            user = self.db.one('SELECT * FROM users WHERE id=?', (user_id,))
            if not user:
                raise ServiceError('NOT_FOUND', '账号不存在', 404)
            display = values.get('display_name', user['display_name'])
            role = values.get('role', user['role'])
            disabled = values.get('disabled', bool(user['disabled']))
            if (not isinstance(display, str) or not display.strip() or len(display) > 256
                    or role not in ('operator', 'admin') or type(disabled) is not bool):
                raise ServiceError('BAD_REQUEST', '账号修改内容无效', 400)
            if user['role'] == 'admin' and not user['disabled'] and (disabled or role != 'admin'):
                count = self.db.one("SELECT COUNT(*) AS n FROM users WHERE role='admin' AND disabled=0")['n']
                if count <= 1:
                    raise ServiceError('LAST_ADMIN', '不能停用最后一个启用的管理员或修改其管理员角色', 409)
            self.db.execute('UPDATE users SET display_name=?,role=?,disabled=? WHERE id=?',
                            (display, role, int(disabled), user_id))
            if disabled or role != user['role']:
                self.db.execute('DELETE FROM sessions WHERE user_id=?', (user_id,))
            audit.write(self.db, 'user_update', actor, ip,
                        detail={'user_id': user_id, 'fields': sorted(values)})
            return public_user(self.db.one('SELECT * FROM users WHERE id=?', (user_id,)))
