"""Local session fixtures for tests only; no production HTTP bypass."""

from contextlib import closing
import secrets
from pathlib import Path
import sqlite3
import time

from backend import auth


def whitelist_file(directory, *emails):
    path = Path(directory) / 'whiteList.txt'
    path.write_text('\n'.join(emails or ('test@gmail.com',)) + '\n', encoding='utf-8')
    return str(path)


def seed_auth_session(email="test@gmail.com", *, expires_at=None):
    allowed, secret, _, _ = auth._config()
    if email not in allowed:
        raise ValueError("Test email must be in the configured allowlist")
    token = secrets.token_urlsafe(32)
    auth.init_auth_db()
    with closing(sqlite3.connect(auth._db_path())) as db:
        with db:
            db.execute(
                "INSERT INTO auth_sessions VALUES (?, ?, ?)",
                (
                    auth._hash(secret, "session", token),
                    email,
                    expires_at if expires_at is not None else int(time.time()) + auth._session_ttl(),
                ),
            )
    return token
