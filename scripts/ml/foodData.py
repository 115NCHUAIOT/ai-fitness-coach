"""讀取衛福部食藥署「食品營養成分資料集」（長表）並轉成一種食物一列。"""
from __future__ import annotations

import zipfile

import pandas as pd

from common import DATA

SOURCE_URL = "https://data.fda.gov.tw/data/opendata/export/20/csv"
FDA_DIR = DATA / "fda"
# 分析項名稱 → 欄位名稱
NUTRIENTS = {"熱量": "kcal", "粗蛋白": "protein_g", "粗脂肪": "fat_g", "總碳水化合物": "carbs_g"}
FEATURES = ["protein_g", "fat_g", "carbs_g"]
# 不會單獨當一餐吃的分類
EXCLUDED_CATEGORIES = {
    "油脂類": "烹調用油，不會單獨當餐點",
    "調味料及香辛料類": "只作調味用，用量很少",
    "糖類": "糖與糖漿多作添加用，不會單獨當餐點",
}


def download() -> None:
    """下載一次即保留；官方提供的 csv 連結實際上是 zip。"""
    if list(FDA_DIR.glob("*.csv")):
        return
    import urllib.request

    FDA_DIR.mkdir(parents=True, exist_ok=True)
    archive = FDA_DIR / "fda20.bin"
    if not archive.exists():
        urllib.request.urlretrieve(SOURCE_URL, archive)
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as bundle:
            bundle.extractall(FDA_DIR)
    else:
        archive.rename(FDA_DIR / "fda20.csv")


def load_long() -> pd.DataFrame:
    download()
    path = next(iter(sorted(FDA_DIR.glob("*.csv"))))
    return pd.read_csv(path, dtype=str, encoding="utf-8-sig", keep_default_na=False)


def load_foods(long: pd.DataFrame) -> pd.DataFrame:
    """每個整合編號一列，欄位是每 100 g 的熱量與三大營養素；缺值保留 NaN。"""
    info = long.drop_duplicates("整合編號").set_index("整合編號")[["食品分類", "樣品名稱", "俗名"]]
    rows = long[long["分析項"].isin(NUTRIENTS)]
    values = pd.to_numeric(rows["每100克含量"].str.strip(), errors="coerce")
    wide = rows.assign(value=values).pivot_table(index="整合編號", columns="分析項", values="value", aggfunc="first")
    return info.join(wide.rename(columns=NUTRIENTS))
