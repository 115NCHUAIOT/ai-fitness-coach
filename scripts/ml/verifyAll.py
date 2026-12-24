"""一個指令跑完所有驗收檢查，結果存成 docs/algorithm/results/verification.json。

執行：app/.venv/Scripts/python.exe scripts/ml/verifyAll.py
需要 app/data/ml 的資料集與已建立的模型；缺少時該項標為「未測試」。
"""
from __future__ import annotations

import json
import os
import random
import re
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import httpx

from common import RESULTS, ROOT, SEED, environment, save_json

sys.path.insert(0, str(ROOT / "app"))
from backend.foodCaleries.integrations import foodClassifier  # noqa: E402
from backend.nutrtion.nutritionCore import service  # noqa: E402
from backend.nutrtion.nutritionCore.db import initialize_local  # noqa: E402
from backend.openStreet.services.routeProfile import CRITERIA, ROUTE_WEIGHTS, rank_candidates  # noqa: E402

PORT = 8002
PASS, FAIL, SKIP = "PASS", "FAIL", "未測試"
# 會和結果 JSON 比對數字的文件（不存在的略過）
DOCUMENTS = ["docs/algorithm/report.md", "README.md", "docs/design.md", "docs/proposal.md",
             "docs/proposal.tex", "docs/readme.md"]


class Skip(Exception):
    pass


# ---------- 飲食服務 ----------
def start_service(folder: Path):
    with socket.socket() as probe:
        if probe.connect_ex(("127.0.0.1", PORT)) == 0:
            raise RuntimeError(f"{PORT} 埠已被其他程式使用，未啟動、也不關閉它")
    env = {**os.environ,
           "FOOD_VISION_PROVIDER": "local", "GEMINI_API_KEY": "", "FOOD_VISION_API_KEY": "",
           "DATA_DIR": str(folder), "FOOD_DATABASE_PATH": str(folder / "food.db"),
           "STORAGE_BACKEND": "local", "DEMO_MODE": "true",
           "FOOD_VISION_DAILY_USER_LIMIT": "100", "FOOD_VISION_DAILY_GLOBAL_LIMIT": "100",
           "NUTRITION_API_BASE_URL": "", "NUTRITION_API_TOKEN": "", "PYTHONPATH": str(ROOT / "app")}
    log = (folder / "service.log").open("w", encoding="utf-8")
    process = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "backend.foodCaleries.foodMain:app", "--port", str(PORT)],
        cwd=ROOT / "app", env=env, stdout=log, stderr=subprocess.STDOUT)
    for _ in range(60):
        time.sleep(1)
        try:
            if httpx.get(f"http://127.0.0.1:{PORT}/health/ready", timeout=2).status_code == 200:
                return process, log
        except httpx.HTTPError:
            if process.poll() is not None:
                break
    stop_service(process, log)
    raise RuntimeError("飲食服務未能啟動")


def stop_service(process, log):
    process.terminate()
    try:
        process.wait(15)
    except subprocess.TimeoutExpired:
        process.kill()
    log.close()


def analyze(client: httpx.Client, path: Path) -> dict:
    body = path.read_bytes()
    declared = client.post("/api/v1/food/uploads",
                           json={"content_type": "image/jpeg", "size_bytes": len(body), "filename": "meal.jpg"})
    declared.raise_for_status()
    data = declared.json()["data"]
    client.put(data["upload"]["upload_url"], headers={"Content-Type": "image/jpeg"}, content=body).raise_for_status()
    created = client.post("/api/v1/food/analyses", json={"image_ref": data["image_ref"], "run_inline": True})
    created.raise_for_status()
    analysis_id = created.json()["data"]["analysis_id"]
    for _ in range(180):
        detail = client.get(f"/api/v1/food/analyses/{analysis_id}").json()["data"]
        if detail["status"] in ("completed", "failed"):
            return detail
        time.sleep(1)
    raise RuntimeError("辨識逾時")


def check_food(records: dict) -> list[tuple[str, str, str]]:
    from food101 import CLASSES, FOOD_ROOT, image_path, splits

    if not FOOD_ROOT.is_dir() or not foodClassifier.model_path().is_file():
        raise Skip("缺少資料集或模型檔")
    data, _ = splits()
    rng = random.Random(SEED)
    names = {c["class"]: c["name_zh"] for c in foodClassifier.classes()}
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        process, log = start_service(Path(folder))
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{PORT}", timeout=60) as client:
                client.post("/api/v1/auth/login",
                            json={"username": "yunrou", "password": "demo-password-yunrou"}).raise_for_status()
                problems = []
                for label in CLASSES:
                    detail = analyze(client, image_path(rng.choice(data["test"][label])))
                    item = (detail["items"] or [{}])[0]
                    predicted = item.get("name")
                    records.setdefault("known", []).append({
                        "true": names[label], "predicted": predicted, "correct": predicted == names[label],
                        "confidence": item.get("confidence"), "kcal": item.get("kcal")})
                    if detail["status"] != "completed" or detail["provider"] != "local" or detail["is_demo"]:
                        problems.append(f"{label}: status={detail['status']} provider={detail['provider']}")
                    elif predicted not in names.values() or item["nutrient_version"] == "model" or not item["food_code"]:
                        problems.append(f"{label}: 沒有對應到營養資料表")
                    elif item["kcal"] is None and item["nutrient_version"] != "missing":
                        problems.append(f"{label}: 有資料來源卻沒有熱量")
                unknown_labels = sorted(data["unknown_test"])[:3]
                unknown_problems = []
                for label in unknown_labels:
                    detail = analyze(client, image_path(rng.choice(data["unknown_test"][label])))
                    item = (detail["items"] or [{}])[0]
                    records.setdefault("unknown", []).append({
                        "true": label, "predicted": item.get("name"), "confidence": item.get("confidence")})
                    if detail["status"] != "completed":
                        unknown_problems.append(f"{label}: {detail['error_code']}")
        finally:
            stop_service(process, log)
    known = records["known"]
    low = sum(r["confidence"] == "low" for r in records["unknown"])
    nulls = sum(r["kcal"] is None for r in known)
    return [
        ("1. 15 類各 1 張：local 辨識、非示範資料、營養表有對應", FAIL if problems else PASS,
         "；".join(problems) or f"{sum(r['correct'] for r in known)}/15 張猜對（僅記錄）；{nulls} 類熱量為 NULL（食藥署無合適成品）"),
        ("2. 3 張不認得的食物流程不出錯", FAIL if unknown_problems else PASS,
         "；".join(unknown_problems) or f"3 張中 {low} 張標為低信心"),
    ]


def check_menu(records: dict):
    with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, {
            "NUTRITION_DB": "sqlite", "NUTRITION_SQLITE_PATH": folder + "/menu.db"}):
        initialize_local()
        problems = []
        for occasion in ("before_run", "after_run"):
            plans = service.recommend(service.Preferences(occasion=occasion, distance_km=10))
            records[occasion] = [p["name"] for p in plans]
            if not plans or not all("cluster_id" in i and i["cluster_name"] for p in plans for i in p["items"]):
                problems.append(f"{occasion}: 沒有結果或缺分群欄位")
            if not any(p["substitutes"] for p in plans):
                problems.append(f"{occasion}: 前 5 組都沒有同群替換")
            avoided = service.recommend(service.Preferences(
                occasion=occasion, distance_km=10, avoid=["egg", "milk"]))
            if not avoided or any(i["allergens"] is None or {"egg", "milk"} & set(i["allergens"])
                                  for p in avoided for i in p["items"]):
                problems.append(f"{occasion}: 指定過敏原後仍出現或沒有結果")
    return [("3. 菜單推薦有結果、含分群欄位與同群替換、過敏原排除", FAIL if problems else PASS, "；".join(problems))]


def check_routes(records: dict):
    sets = json.loads((ROOT / "tests" / "data" / "routeCandidates.json").read_text(encoding="utf-8"))["sets"]
    problems = []
    for preference in ROUTE_WEIGHTS:
        for entry in sets:
            ranked = rank_candidates([dict(c) for c in entry["candidates"]], entry["target_km"], preference)
            if not all(set(c["score"]["criteria"]) == set(CRITERIA) for c in ranked):
                problems.append(f"{preference}/{entry['origin']}")
        records[preference] = len(sets)
    return [("4. 三種偏好的路線評分含各準則分數", FAIL if problems or not sets else PASS, "；".join(problems))]


# ---------- 文件數字 ----------
def json_numbers(value, found: set):
    if isinstance(value, dict):
        for item in value.values():
            json_numbers(item, found)
    elif isinstance(value, list):
        for item in value:
            json_numbers(item, found)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        found.add(f"{value:.4f}")


def check_numbers(records: dict):
    """文件中所有四位小數都必須出現在結果 JSON；自動產生的表格區塊必須和重新產生的一致。"""
    from resultTables import blocks

    found: set[str] = set()
    for path in RESULTS.glob("*.json"):
        if path.name != "verification.json":
            json_numbers(json.loads(path.read_text(encoding="utf-8")), found)
    generated = blocks()
    problems, checked, tables = [], 0, 0
    for name in DOCUMENTS:
        path = ROOT / name
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for number in re.findall(r"(?<![\d.])\d+\.\d{4}(?![\d.])", re.sub(r"https?://[^\s>)}]+", "", text)):  # DOI 網址不是實驗數字
            checked += 1
            if number not in found:
                problems.append(f"{name}: {number} 不在結果 JSON")
        for key, body in re.findall(r"<!-- results:(\w+) -->\n(.*?)<!-- /results -->", text, re.S):
            tables += 1
            if body.strip() != generated[key].strip():
                problems.append(f"{name}: 表格 {key} 和結果 JSON 不一致")
    records.update(numbers=checked, tables=tables)
    if not (ROOT / "docs/algorithm/report.md").is_file():
        return [("5. 文件數字與結果 JSON 一致", SKIP, "尚未產生 report.md")]
    return [("5. 文件數字與結果 JSON 一致", FAIL if problems or not checked else PASS,
             "；".join(problems[:10]) or f"比對 {checked} 個四位小數、{tables} 個表格區塊")]


# ---------- Git 內容 ----------
def check_git(records: dict):
    def git(*args):
        return subprocess.run(["git", "-c", "core.quotePath=false", *args], cwd=ROOT, check=True,
                              capture_output=True, encoding="utf-8").stdout.splitlines()

    files = sorted(set(git("ls-files")) | set(git("ls-files", "--others", "--exclude-standard")))
    secret = re.compile(rb"AIza[0-9A-Za-z_\-]{30,}|sk-[A-Za-z0-9]{32,}|-----BEGIN [A-Z ]*PRIVATE KEY-----")
    problems = []
    for name in files:
        path = ROOT / name
        if not path.is_file():
            continue
        if path.stat().st_size > 20 * 1024 * 1024:
            problems.append(f"超過 20 MB：{name}")
            continue
        if name.startswith("app/data/") or "food-101" in name:
            problems.append(f"資料集檔案：{name}")
        if re.search(r"(^|/)\.env(\.food)?$|\.db$|config/config\.yaml$|whiteList\.txt$", name):
            problems.append(f"私有設定或資料庫：{name}")
        if secret.search(path.read_bytes()):
            problems.append(f"疑似金鑰：{name}")
    records["files"] = len(files)
    return [("6. Git 內沒有資料集圖片、金鑰或超過 20 MB 的檔案", FAIL if problems else PASS,
             "；".join(problems[:10]) or f"檢查 {len(files)} 個檔案")]


def main() -> int:
    checks, records = [], {}
    for title, function in (("飲食服務", check_food), ("菜單推薦", check_menu), ("路線評分", check_routes),
                            ("文件數字", check_numbers), ("Git 內容", check_git)):
        detail = records.setdefault(title, {})
        try:
            results = function(detail)
        except Skip as exc:
            results = [(title, SKIP, str(exc))]
        except Exception as exc:
            results = [(title, FAIL, f"{type(exc).__name__}: {exc}")]
        for check, status, note in results:
            checks.append({"check": check, "status": status, "detail": note})
            print(f"{status}  {check}  {note}")
    save_json(RESULTS / "verification.json", {
        "environment": environment(), "checks": checks, "records": records,
        "not_tested_locally": ["數位人像、口型、LiveTalking、MuseTalk、S2S 語音（本機顯示卡不足，未啟動也未安裝）"],
    })
    return 1 if any(c["status"] == FAIL for c in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
