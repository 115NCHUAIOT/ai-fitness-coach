"""Private stdio MCP server. The host supplies the verified user scope."""
import os
from datetime import date
from typing import Any

from mcp.server.fastmcp import FastMCP

from .service import Preferences, context, recommend

server = FastMCP("nutrition")


@server.tool()
def get_nutrition_context(day: date) -> dict[str, Any]:
    """Summarize confirmed food records for the signed-in user and local calendar date."""
    return context(os.environ["NUTRITION_OWNER"], day)


@server.tool()
def recommend_meal_plan(preferences: Preferences) -> dict[str, Any]:
    """Preview convenience-store meal combos for a run: before/after, distance, weight,
    budget, stores, diet and allergens. Preview only; saving needs user confirmation."""
    plans = recommend(preferences)
    if not plans:
        message = "目前沒有符合全部條件的搭配，可放寬預算、通路或排除條件。"
    elif any(p["data_status"] != "verified" for p in plans):
        message = "部分商品營養值尚未依包裝標示查核，僅供參考；購買時請以包裝標示為準。"
    else:
        message = "營養值依包裝標示整理，僅供一般飲食參考，非醫療建議。"
    if any(p["price_basis"] == "estimate" for p in plans):
        message += "價格為估計值，非實際售價，請以門市標價為準。"
    elif any(p["price_basis"] == "wholesale" for p in plans):
        message += "價格由批發行情換算，通常低於零售價。"
    return {"plans": plans, "message": message}


if __name__ == "__main__":
    server.run()
