import os
import sqlite3
from contextlib import closing
from pathlib import Path

import httpx


def sqlite_path():
    return Path(os.environ.get("NUTRITION_SQLITE_PATH", str(Path(__file__).resolve().parents[3] / "data/nutrition.db")))


def backend():
    mode = os.environ.get("NUTRITION_DB", "sqlite")
    if mode not in {"sqlite", "d1"} or (os.getenv("VERCEL") and mode != "d1"):
        raise RuntimeError("Select D1 on Vercel or SQLite for local use.")
    return mode


def query(sql, params=()):
    if backend() == "sqlite":
        with closing(sqlite3.connect(sqlite_path(), timeout=5)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys=ON")
            return [dict(row) for row in conn.execute(sql, params)]
    account = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    database = os.environ["CLOUDFLARE_D1_DATABASE_ID"]
    response = httpx.post(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/d1/database/{database}/query",
        headers={"Authorization": "Bearer " + os.environ["CLOUDFLARE_API_TOKEN"]},
        json={"sql": sql, "params": list(params)}, timeout=8,
    )
    response.raise_for_status()
    body = response.json()
    if not body.get("success") or not body["result"][0].get("success"):
        raise RuntimeError("D1 query failed.")
    return body["result"][0]["results"]


def initialize_local():
    if backend() != "sqlite":
        raise RuntimeError("Use the documented D1 migration command.")
    root = Path(__file__).resolve().parents[2]
    sqlite_path().parent.mkdir(parents=True, exist_ok=True)
    migrations = sorted((root / "migrations/nutrition").glob("*.sql"))
    seeds = sorted((root / "seeds").glob("*.sql"))
    with closing(sqlite3.connect(sqlite_path())) as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS nutrition_migration (name TEXT PRIMARY KEY)")
        done = {r[0] for r in conn.execute("SELECT name FROM nutrition_migration")}
        # Each migration runs once (ALTER TABLE is not repeatable); seeds are upserts.
        script = []
        for path in migrations:
            if path.name not in done:
                script.append(path.read_text(encoding="utf-8"))
                script.append(f"INSERT INTO nutrition_migration VALUES ('{path.name}');")
        script += [path.read_text(encoding="utf-8") for path in seeds]
        conn.executescript("PRAGMA foreign_keys=ON; BEGIN;\n" + "\n".join(script) + "\nCOMMIT;")

if __name__ == "__main__":
    initialize_local()
