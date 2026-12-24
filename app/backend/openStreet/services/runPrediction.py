"""跑步預測：消耗熱量、完成時間、路線難度、補水量與最佳出發時段。

全部用固定公式計算，不呼叫語言模型。結果是估計值，不是醫療建議。
缺少的資料回傳 None，不用猜的數字補上。
"""

from datetime import datetime, timedelta

from backend.openStreet.services.routes import TAIPEI

DEFAULT_WEIGHT_KG = 60.0
DEFAULT_PACE_MIN_PER_KM = 6.0
KCAL_PER_L_O2 = 5
HOUR = timedelta(hours=1)

# 以下門檻由小組自訂，不是官方標準。每項低於第一個值是輕鬆，低於第二個值是中等，其餘是吃力。
LEVELS = ("輕鬆", "中等", "吃力")
DISTANCE_KM = (5, 10)
ASCENT_M = (50, 150)
TEMPERATURE_C = (25, 30)
COLD_C = 5

# 流汗率（60 kg，公升／小時），依氣溫查表；濕度 80% 以上加 0.1。
SWEAT_L_PER_H = ((20, 0.5), (25, 0.6), (30, 0.7), (float("inf"), 0.9))
BEFORE_ML = 200
AFTER_MIN_ML = 200
LONG_RUN_MIN = 45

# 出發時段：罰分最低的小時最適合，同分取較早的。
FIRST_HOUR, LAST_HOUR = 5, 21
MIN_HOURS_LEFT = 3
COMFORT_C = (15, 20)
HOT_C, STOP_C, STOP_APPARENT_C = 32, 35, 40
RAIN_PCT = 50


def round_to(value, step):
    return int(value / step + 0.5) * step


def oxygen_ml(pace):
    """ACSM 跑步公式的平路攝氧量（ml/kg/min），含安靜時的 3.5。"""
    return 0.2 * 1000 / pace + 3.5


def calories(distance_km, weight_kg, pace, ascent_m):
    flat = oxygen_ml(pace) * distance_km * pace * weight_kg * KCAL_PER_L_O2 / 1000
    climb = 0.9 * ascent_m * weight_kg * KCAL_PER_L_O2 / 1000 if ascent_m is not None else None
    return {"kcal": round(flat + (climb or 0)), "flat_kcal": round(flat),
            "climb_kcal": None if climb is None else round(climb)}


def duration(distance_km, pace, ascent_m, departure):
    flat_s = distance_km * pace * 60
    climb_s = 0.9 * ascent_m / oxygen_ml(pace) * 60 if ascent_m is not None else None
    seconds = round_to(flat_s + (climb_s or 0), 5)
    return {"seconds": seconds, "flat_s": round(flat_s),
            "climb_s": None if climb_s is None else round_to(climb_s, 5),
            "finish_at": (departure + timedelta(seconds=seconds)).isoformat()}


def _level(value, limits):
    return None if value is None else sum(value >= limit for limit in limits)


def difficulty(distance_km, ascent_m, temperature_c):
    levels = {"distance": _level(distance_km, DISTANCE_KM), "ascent": _level(ascent_m, ASCENT_M),
              "temperature": _level(temperature_c, TEMPERATURE_C)}
    if temperature_c is not None and temperature_c < COLD_C:
        levels["temperature"] = 1
    known = [level for level in levels.values() if level is not None]
    points = sum(known)
    # 總分 0–1 輕鬆、2–3 中等、4 以上吃力；任何一項吃力，整體至少中等。
    overall = max(2 if points >= 4 else 1 if points >= 2 else 0, 1 if 2 in known else 0)
    return {"level": LEVELS[overall],
            "criteria": {key: None if level is None else LEVELS[level] for key, level in levels.items()},
            "missing": [key for key, level in levels.items() if level is None]}


def hydration(minutes, weight_kg, temperature_c, humidity_pct):
    if temperature_c is None:
        return None
    rate = next(value for limit, value in SWEAT_L_PER_H if temperature_c < limit)
    if humidity_pct is not None and humidity_pct >= 80:
        rate += 0.1
    sweat = rate * weight_kg / 60 * minutes / 60 * 1000
    # 短跑途中口渴再喝；長跑途中補流汗量的六成，不超過流汗量，避免喝太多。
    during = round_to(sweat * 0.6, 50) if minutes >= LONG_RUN_MIN else 0
    after = max(AFTER_MIN_ML, round_to((sweat - during) * 1.25, 50))
    return {"total_ml": BEFORE_ML + during + after, "before_ml": BEFORE_ML, "during_ml": during,
            "after_ml": after, "sweat_ml": round_to(sweat, 10),
            "temperature_c": temperature_c, "humidity_pct": humidity_pct}


def _rain_pct(slot):
    """沒有降雨機率時，用雨量換成約略的等級，只用來排序。"""
    if slot.get("rain_pct") is not None:
        return slot["rain_pct"]
    rain = slot.get("precipitation_mm")
    return None if rain is None else 0 if rain == 0 else 50 if rain < 1 else 80


def _rate_hour(at, slot):
    temperature, rain = slot.get("temperature_c"), _rain_pct(slot)
    apparent, condition = slot.get("apparent_c"), slot.get("condition") or ""
    warnings = []
    if "雷" in condition:
        warnings.append("雷雨")
    if temperature is not None and temperature >= HOT_C or apparent is not None and apparent >= STOP_APPARENT_C:
        warnings.append("高溫")
    if rain is not None and rain >= RAIN_PCT:
        warnings.append("可能下雨")
    penalty = None
    stop = "雷" in condition or (temperature or 0) >= STOP_C or (apparent or 0) >= STOP_APPARENT_C
    if temperature is not None and rain is not None and not stop:
        low, high = COMFORT_C
        penalty = 3 * max(0, temperature - high, low - temperature) + 0.2 * rain
    return {"at": at.isoformat(), "temperature_c": temperature, "rain_pct": slot.get("rain_pct"),
            "precipitation_mm": slot.get("precipitation_mm"), "warnings": warnings,
            "penalty": None if penalty is None else round(penalty, 1)}


def best_start(slots, now):
    """比較今天剩下的整點；剩不到三個小時就改看明天。"""
    now = now.astimezone(TAIPEI)
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    hours = [day + HOUR * h for h in range(FIRST_HOUR, LAST_HOUR + 1) if day + HOUR * h > now]
    tomorrow = len(hours) < MIN_HOURS_LEFT
    if tomorrow:
        hours = [day + HOUR * (24 + h) for h in range(FIRST_HOUR, LAST_HOUR + 1)]
    rated = [_rate_hour(at, slots[at]) for at in hours if slots.get(at)]
    usable = [hour for hour in rated if hour["penalty"] is not None]
    if not any(hour["temperature_c"] is not None for hour in rated):
        return None
    best = min(usable, key=lambda hour: hour["penalty"])["at"] if usable else None
    return {"day": "明天" if tomorrow else "今天", "best_at": best, "hours": rated}


def predict(distance_km, ascent_m, weight_kg, pace, departure, now, slots):
    """slots 是 {台灣時間整點: 天氣}；查不到天氣時傳空字典。"""
    slot = slots.get(departure.astimezone(TAIPEI).replace(minute=0, second=0, microsecond=0)) or {}
    temperature, humidity = slot.get("temperature_c"), slot.get("humidity_pct")
    time = duration(distance_km, pace, ascent_m, departure.astimezone(TAIPEI))
    return {
        "calories": calories(distance_km, weight_kg, pace, ascent_m),
        "duration": time,
        "difficulty": difficulty(distance_km, ascent_m, temperature),
        "hydration": hydration(time["seconds"] / 60, weight_kg, temperature, humidity),
        "best_start": best_start(slots, now),
        "inputs": {"distance_km": distance_km, "ascent_m": ascent_m, "weight_kg": weight_kg,
                   "pace_min_per_km": pace, "departure_at": departure.astimezone(TAIPEI).isoformat()},
    }
