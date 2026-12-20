"""Standalone local email authentication router."""
from contextlib import closing, contextmanager
import hashlib
import hmac
import os
from pathlib import Path
import re
import secrets
import smtplib
import sqlite3
import time
from email.message import EmailMessage

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import HTMLResponse
from pydantic import BaseModel

router = APIRouter()
CODE_TTL = 600
SESSION_TTL = 86400
MAX_ATTEMPTS = 5
RATE_WINDOW = 3600
RATE_LIMIT = 5
COOKIE = "auth_session"
MIGRATION = Path(__file__).resolve().parent / "migrations/auth/0001_auth.sql"
WHITELIST = Path(__file__).resolve().parents[2] / "config" / "whiteList.txt"
# A per-process key allows local use without extra configuration. Sessions then
# expire on restart unless AUTH_SECRET is explicitly configured.
_EPHEMERAL_SECRET = secrets.token_urlsafe(32)


def _config():
    path = Path(os.environ.get('AUTH_WHITELIST_PATH') or WHITELIST)
    try:
        lines = path.read_text(encoding='utf-8-sig').splitlines()
    except (OSError, UnicodeError):
        raise HTTPException(503, 'Authentication is not configured') from None
    allowed = {line.strip().lower() for line in lines if line.strip() and not line.lstrip().startswith('#')}
    secret = os.environ.get('AUTH_SECRET', '').strip() or _EPHEMERAL_SECRET
    if not allowed or len(secret) < 32 or any(not _valid_email(email) for email in allowed):
        raise HTTPException(503, 'Authentication is not configured')
    return allowed, secret, os.environ.get('GMAIL_USER', '').strip(), os.environ.get('GMAIL_APP_PASSWORD', '').strip()


def _valid_email(email):
    return bool(re.fullmatch(r"[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@gmail\.com", email))


def _db_path():
    return os.environ.get('AUTH_DB_PATH') or str(Path(__file__).resolve().parents[1] / 'data' / 'auth.db')


def init_auth_db(path=None):
    database = Path(path or _db_path())
    database.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(database)) as db:
        db.executescript(MIGRATION.read_text(encoding='utf-8'))
    if os.name != 'nt':
        database.chmod(0o600)


def _hash(secret, domain, value):
    return hmac.new(secret.encode(), (domain + ':' + value).encode(), hashlib.sha256).hexdigest()


def _positive_int_setting(name, default):
    raw = os.environ.get(name, '').strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        raise HTTPException(503, 'Authentication is not configured') from None
    if value < 1:
        raise HTTPException(503, 'Authentication is not configured')
    return value


def _code_ttl():
    return _positive_int_setting('AUTH_CODE_TTL_SECONDS', CODE_TTL)


def _session_ttl():
    return _positive_int_setting('AUTH_SESSION_TTL_HOURS', SESSION_TTL // 3600) * 3600


def origin_allowed(origin, scheme, host):
    configured = os.environ.get('AUTH_PUBLIC_ORIGIN', '').strip().rstrip('/')
    expected = configured or f'{scheme}://{host}'
    return bool(origin) and hmac.compare_digest(origin, expected)


def _origin(request):
    origin = request.headers.get('origin')
    if not origin_allowed(origin, request.url.scheme, request.headers.get('host', '')):
        raise HTTPException(403, 'Invalid origin')


def _email(value, allowed):
    email = value.strip().lower()
    if not _valid_email(email) or email not in allowed:
        raise HTTPException(403, 'Email is not allowed')
    return email


@contextmanager
def _connect():
    init_auth_db()
    with closing(sqlite3.connect(_db_path(), timeout=10)) as db:
        with db:
            yield db


def _send(email, code, user, password, ttl_seconds):
    msg = EmailMessage()
    msg['From'], msg['To'], msg['Subject'] = user, email, 'AI Fitness Coach 登入驗證碼'
    ttl_minutes = max(1, (ttl_seconds + 59) // 60)
    msg.set_content(f'你的登入驗證碼是 {code}，有效時間為 {ttl_minutes} 分鐘。若非本人操作，請忽略此郵件。')
    with smtplib.SMTP_SSL('smtp.gmail.com', 465, timeout=10) as smtp:
        smtp.login(user, password)
        smtp.send_message(msg)


class EmailInput(BaseModel):
    email: str


class VerifyInput(EmailInput):
    code: str


@router.post('/auth/login')
def login_with_whitelist(data: EmailInput, request: Request, response: Response):
    _origin(request)
    allowed, secret, _, _ = _config()
    email = _email(data.email, allowed)
    session_ttl = _session_ttl()
    token = secrets.token_urlsafe(32)
    with _connect() as db:
        db.execute('INSERT INTO auth_sessions VALUES (?, ?, ?)',
                   (_hash(secret, 'session', token), email, int(time.time()) + session_ttl))
    secure = os.environ.get('AUTH_COOKIE_SECURE', str(request.url.scheme == 'https')).lower() != 'false'
    response.set_cookie(COOKIE, token, max_age=session_ttl, httponly=True, secure=secure, samesite='strict', path='/')
    return {'ok': True}


@router.post('/auth/request-code')
def request_code(data: EmailInput, request: Request):
    _origin(request)
    allowed, secret, user, password = _config()
    if not user or not password:
        raise HTTPException(503, 'Email verification is not configured')
    email = data.email.strip().lower()
    if not _valid_email(email):
        raise HTTPException(400, 'Invalid email')
    code_ttl = _code_ttl()
    now = int(time.time())
    buckets = [_hash(secret, 'rate-email', email),
               _hash(secret, 'rate-ip', request.client.host if request.client else 'unknown')]
    with _connect() as db:
        db.execute('BEGIN IMMEDIATE')
        db.execute('DELETE FROM auth_rate_events WHERE occurred_at <= ?', (now - RATE_WINDOW,))
        if any(db.execute('SELECT count(*) FROM auth_rate_events WHERE bucket=?', (b,)).fetchone()[0] >= RATE_LIMIT for b in buckets):
            raise HTTPException(429, 'Too many requests')
        db.executemany('INSERT INTO auth_rate_events VALUES (?, ?)', [(b, now) for b in buckets])
    if email not in allowed:
        return {'ok': True}
    code = f'{secrets.randbelow(100000000):08d}'
    with _connect() as db:
        db.execute('INSERT OR REPLACE INTO auth_codes VALUES (?, ?, ?, 0)',
                   (email, _hash(secret, 'code', email + ':' + code), now + code_ttl))
    try:
        _send(email, code, user, password, code_ttl)
    except (OSError, smtplib.SMTPException):
        # Invalidate only this particular code if sending fails.
        with _connect() as db:
            db.execute('DELETE FROM auth_codes WHERE email=? AND code_hash=?',
                       (email, _hash(secret, 'code', email + ':' + code)))
        raise HTTPException(503, 'Unable to send code')
    return {'ok': True}


@router.post('/auth/verify')
def verify(data: VerifyInput, request: Request, response: Response):
    _origin(request)
    allowed, secret, _, _ = _config()
    try:
        email = _email(data.email, allowed)
    except HTTPException:
        raise HTTPException(401, 'Invalid or expired code') from None
    now = int(time.time())
    session_ttl = _session_ttl()
    token = secrets.token_urlsafe(32)
    valid = False
    with _connect() as db:
        db.execute('BEGIN IMMEDIATE')
        row = db.execute('SELECT code_hash, expires_at, attempts FROM auth_codes WHERE email=?', (email,)).fetchone()
        if row:
            if row[1] <= now or row[2] >= MAX_ATTEMPTS:
                db.execute('DELETE FROM auth_codes WHERE email=?', (email,))
            elif re.fullmatch(r'[0-9]{8}', data.code) and hmac.compare_digest(row[0], _hash(secret, 'code', email + ':' + data.code)):
                db.execute('DELETE FROM auth_codes WHERE email=?', (email,))
                db.execute('INSERT INTO auth_sessions VALUES (?, ?, ?)', (_hash(secret, 'session', token), email, now + session_ttl))
                valid = True
            else:
                db.execute('UPDATE auth_codes SET attempts=attempts+1 WHERE email=?', (email,))
    if not valid:
        raise HTTPException(401, 'Invalid or expired code')
    secure = os.environ.get('AUTH_COOKIE_SECURE', str(request.url.scheme == 'https')).lower() != 'false'
    response.set_cookie(COOKIE, token, max_age=session_ttl, httponly=True, secure=secure, samesite='strict', path='/')
    return {'ok': True}


def session_email(request):
    allowed, secret, _, _ = _config()
    token = request.cookies.get(COOKIE, '')
    if not token:
        return None
    with _connect() as db:
        row = db.execute('SELECT email FROM auth_sessions WHERE session_hash=? AND expires_at>?',
                         (_hash(secret, 'session', token), int(time.time()))).fetchone()
    return row[0] if row and row[0] in allowed else None


def valid_session(request):
    return session_email(request) is not None


@router.get('/auth/status')
def status(request: Request):
    return {'authenticated': valid_session(request)}


@router.post('/auth/logout')
def logout(request: Request, response: Response):
    _origin(request)
    _, secret, _, _ = _config()
    token = request.cookies.get(COOKIE, '')
    with _connect() as db:
        db.execute('DELETE FROM auth_sessions WHERE session_hash=?', (_hash(secret, 'session', token),))
    response.delete_cookie(COOKIE, secure=os.environ.get('AUTH_COOKIE_SECURE', str(request.url.scheme == 'https')).lower() != 'false', httponly=True, samesite='strict')
    return {'ok': True}


@router.get('/login', response_class=HTMLResponse)
def login():
    html = '''<!doctype html>
<html lang="zh-Hant-TW">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
  <style>
    * { box-sizing: border-box; }
    :root { color-scheme: light; }
    body { margin: 0; min-height: 100vh; display: grid; place-items: center;
      padding: max(16px, env(safe-area-inset-top)) 16px max(16px, env(safe-area-inset-bottom));
      background: #fff; color: #20242a; font: 16px system-ui, sans-serif; }
    form { width: min(100%, 360px); display: grid; gap: 12px; }
    label { display: grid; gap: 6px; }
    input, button { width: 100%; min-height: 44px; padding: 10px 12px;
      border: 1px solid #c9cdd4; border-radius: 8px; font: inherit; }
    input { background: #fff; color: inherit; }
    button { border: 0; background: #244d47; color: #fff; cursor: pointer; }
    :focus-visible { outline: 3px solid #e2a832; outline-offset: 2px; }
    #status { min-height: 1.5em; margin: 0; }
  </style>
</head>
<body>
  <form id="form">
    <label for="email">電子郵件</label>
    <input id="email" type="email" required autocomplete="email" autocapitalize="none">
    <button type="submit">登入</button>
    <p id="status" role="status" aria-live="polite"></p>
  </form>
  <script>
    const email = document.querySelector('#email');
    const status = document.querySelector('#status');
    document.querySelector('#form').onsubmit = async event => {
      event.preventDefault();
      try {
        const response = await fetch('/auth/login', { method: 'POST',
          headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ email: email.value }) });
        if (response.ok) { location.replace('/'); return; }
        status.textContent = response.status === 503 ? '白名單尚未設定，請聯絡管理員。'
          : response.status === 403 ? '此 Gmail 不在白名單中，或請求來源無效。'
          : '登入失敗，請稍後再試。';
      } catch {
        status.textContent = '連線失敗，請稍後再試。';
      }
    };
  </script>
</body>
</html>'''
    return HTMLResponse(html, headers={'Cache-Control': 'no-store'})
