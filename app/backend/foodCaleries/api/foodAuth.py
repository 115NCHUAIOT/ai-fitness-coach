"""Standalone session & Bearer auth for food module (overridable when mounted in main app)."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import time
from typing import Any
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from backend.foodCaleries.schemas.food import ErrorResult, LoginRequest, Result, UserInfo

SESSION_COOKIE_NAME = "afc_food_session"
SESSION_TTL_SECONDS = 86400 * 7
bearer_scheme = HTTPBearer(auto_error=False)

DEMO_USERS: dict[str, dict[str, str]] = {
    "yunrou": {
        "user_id": "user-yunrou",
        "username": "yunrou",
        "display_name": "允柔（展示帳號）",
        "password": "demo-password-yunrou",
        "token": "demo-token-yunrou",
        "timezone": "Asia/Taipei",
    },
    "runner2": {
        "user_id": "user-runner2",
        "username": "runner2",
        "display_name": "跑者二號（隔離測試）",
        "password": "demo-password-runner2",
        "token": "demo-token-runner2",
        "timezone": "Asia/Taipei",
    },
}


class AuthProblem(Exception):
    def __init__(self, code: str, message: str, status_code: int = 401):
        super().__init__(message)
        self.code = code
        self.status_code = status_code


def _session_secret() -> bytes:
    return os.getenv("SESSION_SECRET", "dev-session-secret").encode("utf-8")


def _demo_enabled() -> bool:
    return os.getenv("DEMO_MODE", "true").strip().lower() in ("1", "true", "yes")


def create_session_cookie_value(user: UserInfo) -> str:
    payload = json.dumps(
        {
            "user_id": user.user_id,
            "username": user.username,
            "display_name": user.display_name,
            "timezone": user.timezone,
            "exp": int(time.time()) + SESSION_TTL_SECONDS,
        },
        separators=(",", ":"),
        sort_keys=True,
    )
    sig = hmac.new(_session_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    import base64

    b64 = base64.urlsafe_b64encode(payload.encode("utf-8")).decode("ascii").rstrip("=")
    return f"{b64}.{sig}"


def parse_session_cookie_value(raw: str) -> UserInfo | None:
    import base64

    try:
        b64, sig = raw.split(".", 1)
        padded = b64 + "=" * (-len(b64) % 4)
        payload_bytes = base64.urlsafe_b64decode(padded.encode("ascii"))
        expected = hmac.new(_session_secret(), payload_bytes, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected):
            return None
        data = json.loads(payload_bytes.decode("utf-8"))
        if int(data.get("exp", 0)) < int(time.time()):
            return None
        return UserInfo(
            user_id=data["user_id"],
            username=data["username"],
            display_name=data["display_name"],
            timezone=data.get("timezone", "Asia/Taipei"),
        )
    except Exception:
        return None


def _user_from_bearer(token: str) -> UserInfo | None:
    raw_map = os.getenv("FOOD_DEMO_TOKENS", "").strip()
    if raw_map:
        try:
            mapping: dict[str, str] = json.loads(raw_map)
            for uid, expected in mapping.items():
                if expected and hmac.compare_digest(token.encode("utf-8"), expected.encode("utf-8")):
                    return UserInfo(user_id=uid, username=uid, display_name=uid)
        except Exception:
            pass
    if _demo_enabled():
        for info in DEMO_USERS.values():
            if hmac.compare_digest(token.encode("utf-8"), info["token"].encode("utf-8")):
                return UserInfo(
                    user_id=info["user_id"],
                    username=info["username"],
                    display_name=info["display_name"],
                    timezone=info["timezone"],
                )
    return None


def _verify_same_origin_for_cookie(request: Request) -> None:
    if request.method in ("GET", "HEAD", "OPTIONS"):
        return
    origin = request.headers.get("origin")
    if not origin:
        return
    req_host = request.headers.get("host", "")
    origin_parts = urlsplit(origin)
    if req_host and origin_parts.netloc and origin_parts.netloc != req_host:
        raise AuthProblem("FORBIDDEN_ORIGIN", "跨來源請求遭到拒絕。", status_code=403)


def get_current_user(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
) -> UserInfo:
    if credentials and credentials.credentials:
        user = _user_from_bearer(credentials.credentials)
        if user:
            return user
        raise HTTPException(status_code=401, detail="無效的授權權杖。")

    cookie_val = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_val:
        _verify_same_origin_for_cookie(request)
        user = parse_session_cookie_value(cookie_val)
        if user:
            return user
    raise HTTPException(status_code=401, detail="請先登入後再操作。")


auth_router = APIRouter(
    prefix="/api/v1",
    tags=["帳號與登入（獨立展示）"],
    responses={401: {"model": ErrorResult}},
)


@auth_router.post("/auth/login")
def login(body: LoginRequest, response: Response) -> Result[dict[str, Any]]:
    if not _demo_enabled():
        raise HTTPException(status_code=403, detail="展示登入未啟用。")
    account = DEMO_USERS.get(body.username.strip())
    if not account or not hmac.compare_digest(body.password, account["password"]):
        raise HTTPException(status_code=401, detail="帳號或密碼錯誤。")
    user = UserInfo(
        user_id=account["user_id"],
        username=account["username"],
        display_name=account["display_name"],
        timezone=account["timezone"],
    )
    cookie_val = create_session_cookie_value(user)
    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=cookie_val,
        httponly=True,
        samesite="lax",
        secure=os.getenv("VERCEL", "") != "",
        max_age=SESSION_TTL_SECONDS,
        path="/",
    )
    return Result(data={"user": user.model_dump(), "bearer_token": account["token"]})


@auth_router.post("/auth/logout")
def logout(response: Response) -> Result[dict[str, bool]]:
    response.delete_cookie(SESSION_COOKIE_NAME, path="/")
    return Result(data={"logged_out": True})


@auth_router.get("/me")
def me(user: UserInfo = Depends(get_current_user)) -> Result[UserInfo]:
    return Result(data=user)
