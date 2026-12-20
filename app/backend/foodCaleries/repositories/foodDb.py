"""SQLite repository helpers, migrations, idempotency, and atomic budget reservation."""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

TAIPEI_TZ = ZoneInfo("Asia/Taipei")
PROJECT_ROOT = Path(__file__).resolve().parents[3]
MODULE_ROOT = Path(__file__).resolve().parents[1]


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_iso(dt: datetime | None = None) -> str:
    target = dt or utc_now()
    return target.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def parse_utc(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def taipei_day_str(dt: datetime | None = None) -> str:
    target = dt or utc_now()
    return target.astimezone(TAIPEI_TZ).date().isoformat()


def db_path() -> Path:
    raw = os.getenv("FOOD_DATABASE_PATH", "").strip()
    if raw:
        return PROJECT_ROOT / raw
    data_dir = os.getenv("DATA_DIR", "data").strip() or "data"
    return (PROJECT_ROOT / data_dir) / "food_calories.db"


@contextmanager
def connect(path: Path | None = None):
    target = path or db_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(target, timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(conn: sqlite3.Connection):
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise


def initialize_food_db(path: Path | None = None) -> None:
    """Apply versioned migrations and idempotent seeds without overwriting user data."""
    migrations_dir = MODULE_ROOT / "migrations"
    seeds_path = MODULE_ROOT / "seeds" / "food_reference.sql"
    with connect(path) as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS food_migrations (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
        )
        applied = {r["name"] for r in conn.execute("SELECT name FROM food_migrations")}
        for mig in sorted(migrations_dir.glob("*.sql")):
            if mig.name not in applied:
                conn.executescript(mig.read_text(encoding="utf-8"))
                conn.execute(
                    "INSERT INTO food_migrations(name, applied_at) VALUES (?, ?)",
                    (mig.name, utc_iso()),
                )
        if seeds_path.exists():
            conn.executescript(seeds_path.read_text(encoding="utf-8"))


def request_digest(payload: Any) -> str:
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class IdempotencyConflictError(Exception):
    pass


def get_idempotent_response(
    conn: sqlite3.Connection, user_id: str, operation: str, key: str, req_hash: str
) -> tuple[int, dict[str, Any]] | None:
    now_iso = utc_iso()
    row = conn.execute(
        """
        SELECT request_hash, status_code, response_json, expires_at
        FROM food_idempotency_records
        WHERE user_id = ? AND operation = ? AND idempotency_key = ?
        """,
        (user_id, operation, key),
    ).fetchone()
    if not row:
        return None
    if row["expires_at"] < now_iso:
        conn.execute(
            """
            DELETE FROM food_idempotency_records
            WHERE user_id = ? AND operation = ? AND idempotency_key = ?
            """,
            (user_id, operation, key),
        )
        return None
    if row["request_hash"] != req_hash:
        raise IdempotencyConflictError("Idempotency-Key 不可重複用於不同的請求內容。")
    return int(row["status_code"]), json.loads(row["response_json"])


def save_idempotent_response(
    conn: sqlite3.Connection,
    user_id: str,
    operation: str,
    key: str,
    req_hash: str,
    status_code: int,
    response_body: dict[str, Any],
    ttl_days: int = 7,
) -> None:
    expires_at = utc_iso(utc_now() + timedelta(days=ttl_days))
    conn.execute(
        """
        INSERT INTO food_idempotency_records(
            user_id, operation, idempotency_key, request_hash, status_code, response_json, expires_at
        )
        VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(user_id, operation, idempotency_key) DO UPDATE SET
            request_hash = excluded.request_hash,
            status_code = excluded.status_code,
            response_json = excluded.response_json,
            expires_at = excluded.expires_at
        """,
        (
            user_id,
            operation,
            key,
            req_hash,
            status_code,
            json.dumps(response_body, ensure_ascii=False),
            expires_at,
        ),
    )


class BudgetExceededError(Exception):
    def __init__(self, message: str, retry_after_seconds: int):
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


def _seconds_until_taipei_midnight(now: datetime | None = None) -> int:
    cur = (now or utc_now()).astimezone(TAIPEI_TZ)
    tomorrow = (cur + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(1, int((tomorrow - cur).total_seconds()))


def reserve_vision_budget(conn: sqlite3.Connection, user_id: str) -> str:
    """Atomically reserve 1 image analysis slot for both user and global daily budgets."""
    user_limit = int(os.getenv("FOOD_VISION_DAILY_USER_LIMIT", "20"))
    global_limit = int(os.getenv("FOOD_VISION_DAILY_GLOBAL_LIMIT", "100"))
    day = taipei_day_str()
    now_iso = utc_iso()
    scopes = ((f"user:{user_id}", user_limit, "個人每日食物辨識次數已達上限"), ("global", global_limit, "全站每日食物辨識額度已達上限"))

    for scope_key, limit, err_msg in scopes:
        conn.execute(
            """
            INSERT OR IGNORE INTO food_vision_budgets(scope_key, day_taipei, used_count, reserved_count, updated_at)
            VALUES (?, ?, 0, 0, ?)
            """,
            (scope_key, day, now_iso),
        )
        cur = conn.execute(
            """
            UPDATE food_vision_budgets
            SET reserved_count = reserved_count + 1, updated_at = ?
            WHERE scope_key = ? AND day_taipei = ? AND (used_count + reserved_count) < ?
            """,
            (now_iso, scope_key, day, limit),
        )
        if cur.rowcount == 0:
            raise BudgetExceededError(
                f"{err_msg}（每日依 Asia/Taipei 00:00 重置）。",
                retry_after_seconds=_seconds_until_taipei_midnight(),
            )
    return day


def settle_vision_budget(conn: sqlite3.Connection, user_id: str, day_taipei: str) -> None:
    """Move 1 reserved slot into used_count (even on failure/retry, consumed quota stays counted)."""
    now_iso = utc_iso()
    for scope_key in (f"user:{user_id}", "global"):
        conn.execute(
            """
            UPDATE food_vision_budgets
            SET reserved_count = MAX(0, reserved_count - 1),
                used_count = used_count + 1,
                updated_at = ?
            WHERE scope_key = ? AND day_taipei = ?
            """,
            (now_iso, scope_key, day_taipei),
        )
