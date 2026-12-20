"""Government public-toilet datasets, refreshed separately from location queries."""

import argparse
import csv
import io
import json
import os
from datetime import date
from functools import lru_cache
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import parse_qs, urlsplit

import httpx
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]
LOCAL = ROOT / "openStreet/seeds/public-toilets-taichung.json"
NATIONAL = ROOT / "openStreet/seeds/public-toilets-taiwan.json"
CATALOG = "https://data.gov.tw/api/v2/rest/dataset/"
MOENV = "https://data.moenv.gov.tw/api/v2/fac_p_07"


def _normalize(rows):
    result = set()
    for row in rows:
        fields = {str(key).strip("\ufeff").lower(): value for key, value in row.items()}
        try:
            lat = float(fields.get("latitude") or fields["緯度"])
            lon = float(fields.get("longitude") or fields["經度"])
        except (KeyError, ValueError, TypeError):
            continue
        if not (21 <= lat <= 27 and 117 <= lon <= 123):
            continue
        name = str(fields.get("name") or fields.get("公廁名稱") or "").strip()
        if name:
            result.add((round(lat, 6), round(lon, 6), name[:100]))
    return sorted(result)


def _write_snapshot(path, rows, source, updated, minimum=1):
    points = _normalize(rows)
    if len(points) < minimum:
        raise ValueError("Public-toilet dataset has insufficient valid coordinates")
    with NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as file:
        temporary = Path(file.name)
        json.dump({"source": source, "date": updated, "points": points},
                  file, ensure_ascii=False, separators=(",", ":"))
        file.write("\n")
    temporary.replace(path)
    return len(points)


def refresh_taichung():
    with httpx.Client(timeout=30, follow_redirects=True) as client:
        metadata = client.get(CATALOG + "84010")
        metadata.raise_for_status()
        dataset = metadata.json()["result"]
        url = next(item["resourceDownloadUrl"] for item in dataset["distribution"]
                   if item["resourceFormat"].upper() == "CSV")
        if urlsplit(url).scheme != "https" or not urlsplit(url).hostname.endswith(".taichung.gov.tw"):
            raise ValueError("Unexpected municipal dataset download host")
        response = client.get(url)
        response.raise_for_status()
        rows = list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))
    return _write_snapshot(LOCAL, rows, "臺中市政府環境保護局・建檔公廁",
                           dataset["modifiedDate"][:10], minimum=1000)


def refresh_national():
    key = os.getenv("MOENV_API_KEY", "").strip()
    with httpx.Client(timeout=30) as client:
        if not key:
            # The data catalog publishes a public resource link whose quota is shared.
            metadata = client.get(CATALOG + "30794")
            metadata.raise_for_status()
            url = next(item["resourceDownloadUrl"] for item in metadata.json()["result"]["distribution"]
                       if item["resourceFormat"].upper() == "JSON")
            key = parse_qs(urlsplit(url).query)["api_key"][0]
        rows = []
        for offset in range(0, 100_000, 1000):
            response = client.get(MOENV, params={
                "api_key": key, "format": "JSON", "limit": 1000, "offset": offset,
                "sort": "number asc",
            })
            response.raise_for_status()
            try:
                page = response.json()["records"]
            except (ValueError, KeyError, TypeError):
                raise ValueError("MOENV public API did not return data (quota or authorization)") from None
            if not isinstance(page, list):
                raise ValueError("Invalid MOENV records")
            rows.extend(page)
            if len(page) < 1000:
                break
        else:
            raise ValueError("MOENV pagination did not terminate")
    # Prevent a quota response or incomplete import from replacing usable national data.
    return _save_national(rows)


def _save_national(rows):
    if len(rows) < 10_000:
        raise ValueError("National public-toilet dataset is incomplete")
    return _write_snapshot(NATIONAL, rows, "環境部環境管理署・全國公廁建檔資料",
                           date.today().isoformat(), minimum=10_000)


def import_national(path):
    """Import a full CSV or JSON downloaded from the official dataset page."""
    text = path.read_text(encoding="utf-8-sig")
    if path.suffix.lower() == ".csv":
        rows = list(csv.DictReader(io.StringIO(text)))
    else:
        payload = json.loads(text)
        rows = payload["records"] if isinstance(payload, dict) else payload
    if not isinstance(rows, list):
        raise ValueError("Invalid official dataset format")
    return _save_national(rows)


@lru_cache(maxsize=4)
def _load(path, modified):
    payload = json.loads(path.read_text(encoding="utf-8"))
    return payload["source"] + "（" + payload["date"] + "）", payload["points"]


def government_toilets(bounds):
    """Use the national snapshot if available, otherwise the bundled Taichung data."""
    west, south, east, north = bounds
    if north < 21 or south > 27 or east < 117 or west > 123:
        return [], None
    for path in (NATIONAL, LOCAL):
        try:
            source, points = _load(path, path.stat().st_mtime_ns)
            elements = [{"lat": lat, "lon": lon, "tags": {"amenity": "toilets", "name": name}}
                        for lat, lon, name in points
                        if south <= lat <= north and west <= lon <= east]
            if elements or path == NATIONAL:
                return elements, source
        except (OSError, KeyError, ValueError, TypeError):
            continue
    return [], None


def main():
    parser = argparse.ArgumentParser(description="Refresh local public-toilet datasets")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--national", action="store_true", help="Refresh MOENV nationwide dataset")
    group.add_argument("--national-file", type=Path, help="Import an official full CSV or JSON")
    args = parser.parse_args()
    load_dotenv(ROOT.parent / "config" / ".env")
    try:
        if args.national_file:
            count = import_national(args.national_file)
        else:
            count = refresh_national() if args.national else refresh_taichung()
    except (httpx.HTTPError, ValueError, OSError, KeyError, TypeError, StopIteration) as exc:
        # Do not print exception URLs that could include credentials.
        parser.exit(1, "Public-toilet refresh failed (" + type(exc).__name__ + "). Existing data retained.\n")
    print(f"Updated {count} public-toilet records.")


if __name__ == "__main__":
    main()
