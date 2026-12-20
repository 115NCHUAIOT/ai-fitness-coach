"""Fill missing prices in seeds/products.csv from docs/nutrtion/priceEstimates.csv.

Dry run (shows the mapping):  python -m nutritionCore.applyPriceEstimates
Write the CSV:                python -m nutritionCore.applyPriceEstimates --write

Only rows without price_twd are touched. A row gets the first estimate whose
"matches" keyword appears in its name; filled rows get price_basis=estimate.
Prices are rough convenience-store estimates, not checked shelf prices.
"""
import csv
import sys
from pathlib import Path

from .importProducts import COLUMNS

ROOT = Path(__file__).resolve().parents[1]
PRODUCTS = ROOT / "seeds" / "products.csv"
ESTIMATES = ROOT.parents[2] / "docs" / "nutrtion" / "priceEstimates.csv"


def main(argv):
    write = "--write" in argv
    with open(ESTIMATES, encoding="utf-8-sig", newline="") as f:
        estimates = [(row, [k for k in row["matches"].split(";") if k]) for row in csv.DictReader(f)]
    with open(PRODUCTS, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f))
    unmatched = []
    for row in rows:
        row.setdefault("price_basis", "")
        if row.get("price_twd"):
            print(f"keep     {row['id']:<32} {row['price_twd']:>4} ({row['price_basis'] or '?'})")
            continue
        hit = next((e for e, keys in estimates if any(k in row["name"] for k in keys)), None)
        if hit is None:
            unmatched.append(row["id"])
            print(f"no match {row['id']:<32} {row['name']}")
            continue
        row["price_twd"], row["price_basis"] = hit["price_twd"], "estimate"
        print(f"estimate {row['id']:<32} {hit['price_twd']:>4}  {row['name']} ← {hit['item']}"
              f"（{hit['serving_assumed']}）")
    if write:
        with open(PRODUCTS, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=COLUMNS, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(rows)
        print(f"Updated {PRODUCTS.relative_to(ROOT)}; now run import_products.")
    else:
        print("Dry run only. Add --write to update the CSV.")
    if unmatched:
        print(f"{len(unmatched)} row(s) without a price: {', '.join(unmatched)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
