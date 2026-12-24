"""替已存的真實候選路線補查線上設施，不重查海拔。

routeCandidates.json 沒有存路線座標，所以先向路線服務重新取得同一批路線，
確認距離和已存的完全相同，才沿用原本的海拔，再向 Overpass 查一次設施。
每個地標完成就存檔；中斷後重跑只會補還沒完成的地標。

查詢：app/.venv/Scripts/python.exe scripts/ml/routeFacilityRecheck.py
套用：app/.venv/Scripts/python.exe scripts/ml/routeFacilityRecheck.py --apply
"""
from __future__ import annotations

from datetime import date
import json
import sys
import time
from unittest.mock import patch

import httpx

from common import DATA, ROOT

sys.path.insert(0, str(ROOT / "app"))
from backend.openStreet.services import dynamic  # noqa: E402
from backend.openStreet.services.facilities import route_facilities  # noqa: E402

CANDIDATES = ROOT / "tests" / "data" / "routeCandidates.json"
PROGRESS = DATA / "routeFacilityRecheck.json"
PAUSE_S = 10
FIELDS = ("toilets", "shops", "source")
REFUSED = []  # (主機, 狀態碼)
_send = httpx.Client.send


def guarded_send(client, request, **kwargs):
    """一旦被限流或拒絕，就不再送出任何請求（包括改查備用服務）。"""
    if REFUSED:
        raise httpx.ConnectError("已被拒絕，不再送出", request=request)
    response = _send(client, request, **kwargs)
    if response.status_code in (403, 406, 429):
        REFUSED.append((request.url.host, response.status_code))
    return response


def load(path, default):
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else default


def save(path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    temporary.replace(path)


def fetch_routes(entry) -> dict:
    """重新取得候選路線，回傳 {距離: 座標}；不查海拔與設施。"""
    found = {}

    def capture(candidates, timing=None):
        for candidate in candidates:
            found[candidate["distance_km"]] = candidate["geojson"].coordinates
            candidate["terrain"] = candidate["facilities"] = None
        return candidates

    with patch.object(dynamic, "enrich_candidates", capture):
        dynamic.plan_pedestrian_route(
            dynamic.RunRequest(lat=entry["lat"], lon=entry["lon"], distance_km=entry["target_km"]),
            dynamic.Strategy(layout="circuit", laps=1))
    return found


def online(facility) -> bool:
    return bool(facility) and facility["shops"] is not None and "Overpass" in facility["source"]


def refused() -> int:
    print(f"被限流或拒絕 {REFUSED}，停止，不要再執行。")
    return 2


def query() -> int:
    with patch.object(httpx.Client, "send", guarded_send):
        return query_all()


def query_all() -> int:
    sets = load(CANDIDATES, None)["sets"]
    progress = load(PROGRESS, {})
    waiting = [s for s in sets if s["origin"] not in progress]
    for index, entry in enumerate(waiting):
        name = entry["origin"]
        if index:
            time.sleep(PAUSE_S)
        try:
            routes = fetch_routes(entry)
        except dynamic.LookupProblem as exc:
            if REFUSED:
                return refused()
            print(f"{name}：路線服務失敗（{exc}），停止。已完成的地標已存檔。")
            return 1
        distances = [c["distance_km"] for c in entry["candidates"]]
        if len(set(distances)) != len(distances) or set(distances) != set(routes):
            print(f"{name}：路線和已存的不同，不能沿用海拔，略過。已存 {sorted(distances)}，這次 {sorted(routes)}")
            continue
        # 路線整條落在興大校園快照範圍時，程式只用本機資料、不查 Overpass（範圍同 facilities.py）。
        if all(120.666 <= lon <= 120.684 and 24.109 <= lat <= 24.129 for d in distances for lon, lat in routes[d]):
            print(f"{name}：路線都在校園快照範圍內，不會查 Overpass，略過。")
            continue
        start = time.perf_counter()
        facilities = route_facilities([routes[d] for d in distances])
        seconds = round(time.perf_counter() - start, 2)
        if REFUSED:
            return refused()
        if not all(online(f) for f in facilities):
            print(f"{name}：沒有查到線上設施資料（{seconds} 秒），停止。已完成的地標已存檔。")
            return 1
        progress[name] = {"checked_on": date.today().isoformat(), "query_s": seconds, "distances": distances,
                          "facilities": [{k: f[k] for k in FIELDS} for f in facilities]}
        save(PROGRESS, progress)
        print(f"{name}：完成（{seconds} 秒）", [(f["toilets"], f["shops"]) for f in facilities])
    print(f"已完成 {len(progress)}／{len(sets)} 個地標")
    return 0 if len(progress) == len(sets) else 1


def apply() -> int:
    data, progress = load(CANDIDATES, None), load(PROGRESS, {})
    if not progress:
        print("還沒有任何完成的地標，不修改檔案。")
        return 1
    count = 0
    for entry in data["sets"]:
        done = progress.get(entry["origin"])
        if not done:
            continue
        assert done["distances"] == [c["distance_km"] for c in entry["candidates"]], entry["origin"]
        for candidate, facility in zip(entry["candidates"], done["facilities"]):
            candidate["facilities"] = facility
        # timing_s 仍是先前沒有線上設施時量到的整段秒數，不可當成有設施資料的規劃時間。
        entry["facility_recheck"] = {"checked_on": done["checked_on"], "query_s": done["query_s"]}
        count += 1
    save(CANDIDATES, data)
    print(f"已更新 {count}／{len(data['sets'])} 組")
    return 0


if __name__ == "__main__":
    raise SystemExit(apply() if "--apply" in sys.argv[1:] else query())
