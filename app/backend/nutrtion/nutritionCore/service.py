import hashlib
import json
from datetime import date
from itertools import combinations
from pathlib import Path
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .db import query

NUTRIENTS = ("kcal", "protein_g", "carbs_g", "fat_g")
STORES = ("7-11", "family", "hilife", "ok")
STORE_NAMES = {"7-11": "7-ELEVEN", "family": "全家", "hilife": "萊爾富", "ok": "OK超商",
               "generic": "各通路常見"}
# Taiwan's mandatory allergen label groups (食品過敏原標示).
ALLERGENS = ("shellfish", "mango", "peanut", "milk", "egg", "tree_nut", "sesame",
             "gluten", "soy", "fish", "sulfite")
Allergen = Literal["shellfish", "mango", "peanut", "milk", "egg", "tree_nut", "sesame",
                   "gluten", "soy", "fish", "sulfite"]

# Coaching heuristics (general sports-nutrition practice, not medical advice).
# Carbohydrate grams per kg body weight by run distance; protein g/kg; pre-run fat cap.
DEFAULT_WEIGHT_KG = 60.0
CARB_G_PER_KG = {
    "before_run": ((5, 0.5), (15, 0.75), (None, 1.0)),
    "after_run": ((5, 0.6), (15, 1.0), (None, 1.2)),
}
PROTEIN_G_PER_KG = {"before_run": 0.1, "after_run": 0.3}
PRE_RUN_FAT_CAP_G = 10.0
MAX_ITEMS = 3
TOP_N = 5
PER_ROLE = 12
# K-means 營養分群的結果（由 scripts/ml/clusterFoods.py 產生）；這個服務只讀檔，不需要 scikit-learn。
CLUSTER_FILE = Path(__file__).resolve().parents[1] / "seeds" / "foodClusters.json"
# 分群只用來找「同群替換」，不影響菜單排序。
MAX_SUBSTITUTES = 2


class Preferences(BaseModel):
    model_config = ConfigDict(extra="forbid")
    occasion: Literal["before_run", "after_run"]
    diet: Literal["omnivore", "vegetarian", "vegan"] = "omnivore"
    avoid: list[Allergen] = Field(default_factory=list, max_length=len(ALLERGENS))
    distance_km: float | None = Field(None, gt=0, le=100, allow_inf_nan=False)
    weight_kg: float | None = Field(None, ge=30, le=200, allow_inf_nan=False)
    budget_twd: int | None = Field(None, gt=0, le=2000)
    stores: list[Literal["7-11", "family", "hilife", "ok"]] = Field(default_factory=list,
                                                                   max_length=4)


def digest(value):
    canonical = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode()).hexdigest()


def targets(p: Preferences):
    weight = p.weight_kg or DEFAULT_WEIGHT_KG
    distance = p.distance_km if p.distance_km is not None else 10.0
    per_kg = next(v for limit, v in CARB_G_PER_KG[p.occasion] if limit is None or distance <= limit)
    return {"carbs_g": round(per_kg * weight, 1),
            "protein_g": round(PROTEIN_G_PER_KG[p.occasion] * weight, 1),
            "fat_max_g": PRE_RUN_FAT_CAP_G if p.occasion == "before_run" else None,
            "assumed_weight": p.weight_kg is None, "assumed_distance": p.distance_km is None}


def food_clusters():
    """讀取分群檔；沒有或格式錯誤時回傳 None，推薦照常運作、只是沒有替換建議。"""
    try:
        data = json.loads(CLUSTER_FILE.read_text(encoding="utf-8"))
        return {"names": {c["id"]: c["name"] for c in data["clusters"]},
                "products": dict(data["products"])}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def eligible_products(p: Preferences):
    rows = query("SELECT * FROM nutrition_product ORDER BY id")
    allowed = set(p.stores or STORES) | {"generic"}
    result = {}
    clusters = food_clusters()
    for row in rows:
        labels = json.loads(row["allergens"]) if row["allergens"] is not None else None
        if row["store"] not in allowed:
            continue
        if (p.diet == "vegan" and row["diet"] != "vegan"
                or p.diet == "vegetarian" and row["diet"] == "omnivore"):
            continue
        if p.avoid and (labels is None or set(p.avoid) & set(labels)):
            continue
        item = {k: row[k] for k in ("id", "store", "name", "role", "serving_desc", "source_url",
                                    "verified_on", "data_status", "diet")}
        item["allergens"] = labels
        item["serving_g"] = None if row["serving_g"] is None else float(row["serving_g"])
        item["price_twd"] = row["price_twd"]
        item["price_basis"] = row.get("price_basis")
        # D1 returns whole REAL values as JSON integers; normalize for stable versions.
        item.update({k: float(row[k]) for k in NUTRIENTS})
        if clusters and row["id"] in clusters["products"]:
            item["cluster_id"] = clusters["products"][row["id"]]
            item["cluster_name"] = clusters["names"].get(item["cluster_id"])
        result[row["id"]] = item
    return result


def valid_combo(items):
    roles = [i["role"] for i in items]
    stores = {i["store"] for i in items} - {"generic"}
    # One shop per meal, each role at most once (two protein sides allowed),
    # and something that supplies carbohydrate.
    once = all(roles.count(r) == 1 for r in set(roles) if r != "protein")
    return (len(stores) <= 1 and once and roles.count("protein") <= 2
            and any(r in ("carb", "main", "fruit") for r in roles))


def build_plan(p: Preferences, items, goal):
    nutrients = {k: round(sum(i[k] for i in items), 2) for k in NUTRIENTS}
    prices = [i["price_twd"] for i in items]
    price = None if None in prices else sum(prices)
    if p.budget_twd is not None and (price is None or price > p.budget_twd):
        return None
    stores = {i["store"] for i in items} - {"generic"}
    store = stores.pop() if stores else "generic"
    plan = {
        "id": "+".join(sorted(i["id"] for i in items)),
        "name": " + ".join(i["name"] for i in items),
        "store": store, "store_name": STORE_NAMES[store],
        "items": items, "nutrients": nutrients, "price_twd": price,
        "price_basis": None if price is None else next(
            (b for b in ("estimate", "wholesale") if any(i["price_basis"] == b for i in items)),
            "retail"),
        "targets": goal,
        "data_status": "verified" if all(i["data_status"] == "verified" for i in items)
                       else "unverified",
    }
    plan["version"] = digest(plan)
    return plan


def score(plan, goal):
    n = plan["nutrients"]
    s = abs(n["carbs_g"] - goal["carbs_g"]) / goal["carbs_g"]
    gap = n["protein_g"] - goal["protein_g"]
    # Extra protein after a run is less of a problem than too little.
    s += (gap * 0.5 if gap > 0 else -gap) / max(goal["protein_g"], 1)
    if goal["fat_max_g"] is not None:
        s += max(0.0, n["fat_g"] - goal["fat_max_g"]) / goal["fat_max_g"]
    return s


def shortlist(items, goal):
    """Keep the PER_ROLE products of each role that best fit the goal on their own."""
    by_role = {}
    for item in items:
        by_role.setdefault(item["role"], []).append(item)
    keep = []
    for role_items in by_role.values():
        role_items.sort(key=lambda i: (score({"nutrients": i}, goal), i["price_twd"] or 0, i["id"]))
        keep += role_items[:PER_ROLE]
    return sorted(keep, key=lambda i: i["id"])


def swap(p: Preferences, items, old, new, goal):
    """把菜單裡的 old 換成 new；不符合通路、角色組合或預算時回傳 None。"""
    combo = sorted((new if i["id"] == old["id"] else i for i in items), key=lambda i: i["id"])
    return build_plan(p, combo, goal) if valid_combo(combo) else None


def replacements(p: Preferences, plan, item, products):
    """item 可換成的同角色商品：(換掉後的 score, 價格, id, 名稱, 商品)。

    名稱和菜單裡任何品項（含自己）相同的不列入；換完要仍符合通路、角色組合與預算。
    """
    goal, items = plan["targets"], plan["items"]
    used_ids, used_names = {i["id"] for i in items}, {i["name"] for i in items}
    for other in products:
        if other["id"] in used_ids or other["name"] in used_names or other["role"] != item["role"]:
            continue
        changed = swap(p, items, item, other, goal)
        if changed:
            yield score(changed, goal), changed["price_twd"] or 0, other["id"], other["name"], other


def best_per_name(options):
    """依分數排序；同名的替代品只留分數最好的一個。"""
    result = {}
    for option in sorted(options, key=lambda o: o[:3]):
        result.setdefault(option[3], option)
    return list(result.values())


def substitutes(p: Preferences, plan, products):
    """每個品項最多 MAX_SUBSTITUTES 個同群、同角色的替代品，依換掉後整組菜單的 score() 排序。

    products 必須是 eligible_products() 的結果，過敏原、飲食型態與通路限制已經套用。
    """
    result = {}
    for item in plan["items"]:
        if item.get("cluster_id") is None:
            continue
        options = best_per_name(o for o in replacements(p, plan, item, products)
                                if o[4].get("cluster_id") == item["cluster_id"])
        if options:
            result[item["id"]] = [{"id": o[2], "name": o[3]} for o in options[:MAX_SUBSTITUTES]]
    return result


def recommend(preferences: Preferences):
    products = eligible_products(preferences).values()
    goal = targets(preferences)
    generic = [i for i in products if i["store"] == "generic"]
    shops = sorted({i["store"] for i in products} - {"generic"})
    groups = [[i for i in products if i["store"] == shop] + generic for shop in shops] or [generic]
    ranked = {}
    for group in groups:
        for size in range(1, MAX_ITEMS + 1):
            for combo in combinations(shortlist(group, goal), size):
                if valid_combo(combo):
                    plan = build_plan(preferences, list(combo), goal)
                    if plan and plan["id"] not in ranked:
                        ranked[plan["id"]] = (score(plan, goal), plan["price_twd"] or 0, plan["id"], plan)
    plans = [r[3] for r in sorted(ranked.values(), key=lambda r: r[:3])[:TOP_N]]
    # version 已經在 build_plan() 算好；替換建議在之後附上，保存時不比對它。
    for plan in plans:
        plan["substitutes"] = substitutes(preferences, plan, products)
    return plans


def find_plan(preferences: Preferences, plan_id: str):
    """Rebuild one combo by id under the same constraints (used when saving)."""
    products = eligible_products(preferences)
    ids = plan_id.split("+")
    if len(ids) > MAX_ITEMS or len(set(ids)) != len(ids) or not all(i in products for i in ids):
        return None
    items = sorted((products[i] for i in ids), key=lambda i: i["id"])
    if not valid_combo(items):
        return None
    return build_plan(preferences, items, targets(preferences))


def context(owner: str, day: date):
    rows = query("""SELECT COUNT(*) AS meals, SUM(kcal) AS kcal, SUM(protein_g) AS protein_g,
                    SUM(carbs_g) AS carbs_g, SUM(fat_g) AS fat_g FROM nutrition_intake
                    WHERE owner=? AND day=?""", [owner, day.isoformat()])
    return {"day": day.isoformat(), "missing_records": rows[0]["meals"] == 0, **rows[0]}


class EnergyBalanceRequest(BaseModel):
    """每日消耗可以直接填，或用身高、年齡、性別估算；這些資料只用於這次計算，不保存。"""
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    day: date
    run_kcal: int = Field(ge=0, le=5000)
    daily_kcal: int | None = Field(None, ge=800, le=6000)
    weight_kg: float | None = Field(None, ge=30, le=200)
    height_cm: float | None = Field(None, ge=120, le=230)
    age: int | None = Field(None, ge=18, le=100)
    sex: Literal["male", "female"] | None = None
    activity: Literal["low", "light", "moderate"] = "low"

    @model_validator(mode="after")
    def daily_or_profile(self):
        if self.daily_kcal is None and None in (self.weight_kg, self.height_cm, self.age, self.sex):
            raise ValueError("請填每日消耗，或完整填寫體重、身高、年齡和性別。")
        return self


# Mifflin-St Jeor 基礎代謝乘上日常活動係數；係數不含這次跑步。
ACTIVITY = {"low": 1.2, "light": 1.375, "moderate": 1.55}


def daily_energy(p: EnergyBalanceRequest):
    if p.daily_kcal is not None:
        return p.daily_kcal
    bmr = 10 * p.weight_kg + 6.25 * p.height_cm - 5 * p.age + (5 if p.sex == "male" else -161)
    return round(bmr * ACTIVITY[p.activity])


def energy_balance(owner: str, p: EnergyBalanceRequest):
    intake = context(owner, p.day)
    daily = daily_energy(p)
    known = not intake["missing_records"] and intake["kcal"] is not None
    return {"day": p.day.isoformat(), "daily_kcal": daily, "daily_estimated": p.daily_kcal is None,
            "run_kcal": p.run_kcal, "available_kcal": daily + p.run_kcal, "meals": intake["meals"],
            "intake_kcal": round(intake["kcal"]) if known else None,
            "remaining_kcal": round(daily + p.run_kcal - intake["kcal"]) if known else None}


class SavePlan(Preferences):
    day: date
    recipe_id: str = Field(min_length=1, max_length=400)
    version: str = Field(pattern="^[a-f0-9]{64}$")


class Conflict(Exception):
    pass


def save(owner, key, request: SavePlan):
    fingerprint = digest(request.model_dump(mode="json"))

    def recall():
        rows = query("SELECT id,fingerprint FROM nutrition_plan WHERE owner=? AND request_key=?",
                     [owner, key])
        if rows and rows[0]["fingerprint"] != fingerprint:
            raise Conflict("請為不同的保存要求使用新的 Idempotency-Key。")
        return rows[0]["id"] if rows else None

    existing = recall()
    if existing:
        return existing
    prefs = Preferences(**request.model_dump(exclude={"day", "recipe_id", "version"}))
    plan = find_plan(prefs, request.recipe_id)
    if not plan or plan["version"] != request.version:
        raise Conflict("菜單內容或條件已變更，請重新預覽。")
    query("""INSERT INTO nutrition_plan(id,owner,request_key,fingerprint,day,snapshot)
             VALUES (?,?,?,?,?,?) ON CONFLICT(owner,request_key) DO NOTHING""",
          [str(uuid4()), owner, key, fingerprint, request.day.isoformat(),
           json.dumps(plan, ensure_ascii=False)])
    return recall()



class ConfirmedMeal(BaseModel):
    day: date
    kcal: float = Field(ge=0, allow_inf_nan=False)
    protein_g: float = Field(ge=0, allow_inf_nan=False)
    carbs_g: float = Field(ge=0, allow_inf_nan=False)
    fat_g: float = Field(ge=0, allow_inf_nan=False)


def sync_confirmed_meal(owner: str, meal_id: str, meal: ConfirmedMeal):
    """Call after confirming or correcting a meal. Safe to retry for the same meal."""
    query("""INSERT INTO nutrition_intake(owner,meal_id,day,kcal,protein_g,carbs_g,fat_g)
             VALUES(?,?,?,?,?,?,?) ON CONFLICT(owner,meal_id) DO UPDATE SET
             day=excluded.day,kcal=excluded.kcal,protein_g=excluded.protein_g,
             carbs_g=excluded.carbs_g,fat_g=excluded.fat_g""",
          [owner, meal_id, meal.day.isoformat(), *(getattr(meal, k) for k in NUTRIENTS)])


def remove_confirmed_meal(owner: str, meal_id: str):
    query("DELETE FROM nutrition_intake WHERE owner=? AND meal_id=?", [owner, meal_id])
