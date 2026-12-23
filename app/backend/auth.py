"""Avatar allowlist capability and same-origin request helpers."""
import hmac
import os
from pathlib import Path
import re
import secrets
import time
import threading

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

router = APIRouter()
WHITELIST = Path(__file__).resolve().parents[2] / 'config' / 'whiteList.txt'
AVATAR_GRANT_COOKIE = 'avatar_grant'
AVATAR_GRANT_MAX_AGE = 1800
_AVATAR_GRANT_SECRET = secrets.token_bytes(32)
_AVATAR_EMAIL_CHECKS = {}
_AVATAR_EMAIL_CHECK_LIMIT = 10
_AVATAR_EMAIL_CHECK_WINDOW = 60


# Process-local, opaque capabilities contain no email or personal identity.
DEMO_GRANT_COOKIE = 'food_nutrition_demo'
DEMO_GRANT_MAX_AGE = 1800
_DEMO_GRANTS: dict[str, float] = {}
_DEMO_GRANTS_LOCK = threading.Lock()


def demo_enabled():
    return os.getenv('DEMO_MODE', 'true').strip().lower() in ('1', 'true', 'yes')


def demo_path_allowed(path):
    return (path == '/api/v1/me'
            or path.startswith('/api/v1/food/')
            or path == '/api/v1/meals' or path.startswith('/api/v1/meals/')
            or path.startswith('/api/nutrition/')
            or path == '/api/meal-plans' or path.startswith('/api/meal-plans/'))


def demo_grant_valid(request):
    with _DEMO_GRANTS_LOCK:
        return (demo_enabled() and
                _DEMO_GRANTS.get(request.cookies.get(DEMO_GRANT_COOKIE, ''), 0) > time.time())


def clear_demo_grant(request, response):
    with _DEMO_GRANTS_LOCK:
        _DEMO_GRANTS.pop(request.cookies.get(DEMO_GRANT_COOKIE, ''), None)
    response.delete_cookie(DEMO_GRANT_COOKIE, path='/', httponly=True, samesite='lax',
                           secure=_secure_cookie(request))


def _secure_cookie(request):
    return (os.environ.get('AUTH_PUBLIC_ORIGIN', '').strip().startswith('https://')
            or request.url.scheme == 'https')


def issue_demo_grant(request, response):
    if not demo_enabled():
        return
    now = time.time()
    token = secrets.token_urlsafe(32)
    with _DEMO_GRANTS_LOCK:
        for expired in [key for key, expiry in _DEMO_GRANTS.items() if expiry <= now]:
            _DEMO_GRANTS.pop(expired, None)
        _DEMO_GRANTS[token] = now + DEMO_GRANT_MAX_AGE
    response.set_cookie(DEMO_GRANT_COOKIE, token, max_age=DEMO_GRANT_MAX_AGE,
                        httponly=True, secure=_secure_cookie(request), samesite='lax', path='/')


@router.post('/auth/logout')
def demo_logout(request: Request, response: Response):
    clear_demo_grant(request, response)
    response.headers['Cache-Control'] = 'no-store'
    return {'logged_out': True}


def _valid_email(value):
    if not isinstance(value, str) or len(value) > 254:
        return False
    return bool(re.fullmatch(r"[a-z0-9!#$%&'*+/=?^_`{|}~-]+(?:\.[a-z0-9!#$%&'*+/=?^_`{|}~-]+)*@(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}", value))


def avatar_allowed(email):
    if not email:
        return False
    try:
        path = Path(os.environ.get('AUTH_WHITELIST_PATH') or WHITELIST)
        allowed = {line.strip().lower() for line in path.read_text(encoding='utf-8-sig').splitlines()
                   if line.strip() and not line.lstrip().startswith('#')}
        return email in allowed
    except (OSError, UnicodeError):
        return False


def _issue_avatar_grant(now=None):
    expires = int(now if now is not None else time.time()) + AVATAR_GRANT_MAX_AGE
    nonce = secrets.token_urlsafe(18)
    payload = f'{expires}.{nonce}'
    signature = hmac.new(_AVATAR_GRANT_SECRET, payload.encode(), 'sha256').hexdigest()
    return f'{payload}.{signature}'


def avatar_grant_valid(request, now=None):
    token = request.cookies.get(AVATAR_GRANT_COOKIE, '')
    try:
        expires, nonce, signature = token.split('.', 2)
        expiry = int(expires)
        if expiry <= int(now if now is not None else time.time()) or not nonce:
            return False
        payload = f'{expires}.{nonce}'
        expected = hmac.new(_AVATAR_GRANT_SECRET, payload.encode(), 'sha256').hexdigest()
        return hmac.compare_digest(signature, expected)
    except (ValueError, TypeError):
        return False


class AvatarEmailCheck(BaseModel):
    email: str = Field(default='', max_length=254)


def _allow_avatar_email_check(request, now=None):
    ip = request.headers.get('cf-connecting-ip', '').strip()
    if not ip:
        ip = request.client.host if request.client else 'unknown'
    current = time.monotonic() if now is None else now
    start, count = _AVATAR_EMAIL_CHECKS.get(ip, (current, 0))
    if current - start >= _AVATAR_EMAIL_CHECK_WINDOW:
        start, count = current, 0
    if count >= _AVATAR_EMAIL_CHECK_LIMIT:
        return False
    _AVATAR_EMAIL_CHECKS[ip] = (start, count + 1)
    if len(_AVATAR_EMAIL_CHECKS) > 4096:
        for key, (bucket_start, _) in list(_AVATAR_EMAIL_CHECKS.items()):
            if current - bucket_start >= _AVATAR_EMAIL_CHECK_WINDOW:
                _AVATAR_EMAIL_CHECKS.pop(key, None)
    return True


@router.post('/auth/avatar-status')
def avatar_status(body: AvatarEmailCheck, request: Request, response: Response):
    clear_demo_grant(request, response)
    if not _allow_avatar_email_check(request):
        response.status_code = 429
        response.headers['Cache-Control'] = 'no-store'
        return {'avatarAllowed': False, 'demoAllowed': False}
    email = body.email.strip().lower()
    allowed = bool(email and _valid_email(email) and avatar_allowed(email))
    response.headers['Cache-Control'] = 'no-store'
    public_origin = os.environ.get('AUTH_PUBLIC_ORIGIN', '').strip()
    secure_cookie = public_origin.startswith('https://') or request.url.scheme == 'https'
    if allowed:
        issue_demo_grant(request, response)
        response.set_cookie(
            AVATAR_GRANT_COOKIE,
            _issue_avatar_grant(),
            max_age=AVATAR_GRANT_MAX_AGE,
            httponly=True,
            secure=secure_cookie,
            samesite='lax',
            path='/',
        )
    else:
        response.delete_cookie(AVATAR_GRANT_COOKIE, path='/', secure=secure_cookie,
                              httponly=True, samesite='lax')
    return {'avatarAllowed': allowed, 'demoAllowed': allowed and demo_enabled()}


def origin_allowed(origin, scheme, host):
    configured = os.environ.get('AUTH_PUBLIC_ORIGIN', '').strip().rstrip('/')
    expected = configured or f'{scheme}://{host}'
    return bool(origin) and hmac.compare_digest(origin, expected)
