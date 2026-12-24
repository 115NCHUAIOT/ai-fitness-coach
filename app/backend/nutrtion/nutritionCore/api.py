import hmac
import json
import os
import sys
from datetime import date
from pathlib import Path
from uuid import UUID

import anyio
from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Query
from fastapi import Path as PathParam
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from .db import query
from .service import (ConfirmedMeal, Conflict, EnergyBalanceRequest, Preferences, SavePlan,
                      energy_balance, remove_confirmed_meal, save, sync_confirmed_meal)

PROJECT_ROOT = Path(__file__).resolve().parents[1]
bearer = HTTPBearer(auto_error=False)


def current_owner(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    accounts = json.loads(os.getenv("NUTRITION_DEMO_TOKENS", "{}"))
    if credentials:
        for owner, token in accounts.items():
            if len(token) >= 32 and hmac.compare_digest(token.encode(), credentials.credentials.encode()):
                return owner
    raise HTTPException(401, "需要登入或有效的展示權杖。")


async def call_tool(owner, tool, arguments):
    keys = ("NUTRITION_DB", "NUTRITION_SQLITE_PATH", "CLOUDFLARE_ACCOUNT_ID",
            "CLOUDFLARE_D1_DATABASE_ID", "CLOUDFLARE_API_TOKEN", "VERCEL")
    env = {k: os.environ[k] for k in keys if k in os.environ}
    env["NUTRITION_OWNER"] = owner
    # Hosted runtimes (e.g. Vercel) may expose dependencies only via sys.path set at
    # startup; pass it on so the MCP child process can import the same packages.
    env["PYTHONPATH"] = os.pathsep.join([str(PROJECT_ROOT), *(p for p in sys.path if p)])
    process = StdioServerParameters(command=sys.executable, cwd=str(PROJECT_ROOT),
                                    args=["-m", "nutritionCore.server"], env=env)
    try:
        with anyio.fail_after(20):
            async with stdio_client(process) as streams, ClientSession(*streams) as session:
                await session.initialize()
                result = await session.call_tool(tool, arguments)
                if result.isError or result.structuredContent is None:
                    raise ValueError("MCP returned no usable result")
                return result.structuredContent
    except TimeoutError as exc:
        raise HTTPException(504, "營養工具逾時，請稍後重試。") from exc
    except Exception as exc:
        raise HTTPException(503, "營養工具暫時無法使用。") from exc


router = APIRouter(prefix="/api")


@router.get("/nutrition/context")
async def summary(day: date, owner: str = Depends(current_owner)):
    return await call_tool(owner, "get_nutrition_context", {"day": day.isoformat()})


@router.post("/nutrition/energy-balance")
def balance(body: EnergyBalanceRequest, owner: str = Depends(current_owner)):
    return energy_balance(owner, body)


@router.post("/meal-plans/preview")
async def preview(body: Preferences, owner: str = Depends(current_owner)):
    return await call_tool(owner, "recommend_meal_plan", {"preferences": body.model_dump()})


@router.post("/meal-plans")
def confirm(body: SavePlan, idempotency_key: str = Header(min_length=1, max_length=128),
            owner: str = Depends(current_owner)):
    try:
        return {"id": save(owner, idempotency_key, body)}
    except Conflict as exc:
        raise HTTPException(409, str(exc)) from exc


@router.get("/meal-plans")
def history(owner: str = Depends(current_owner), offset: int = Query(0, ge=0)):
    rows = query("""SELECT id,day,snapshot FROM nutrition_plan WHERE owner=?
                    ORDER BY day DESC,id LIMIT 50 OFFSET ?""", [owner, offset])
    return [{"id": r["id"], "day": r["day"], "plan": json.loads(r["snapshot"])} for r in rows]


@router.get("/meal-plans/{plan_id}")
def detail(plan_id: UUID, owner: str = Depends(current_owner)):
    rows = query("SELECT day,snapshot FROM nutrition_plan WHERE owner=? AND id=?",
                 [owner, str(plan_id)])
    if not rows:
        raise HTTPException(404, "找不到菜單。")
    return {"id": plan_id, "day": rows[0]["day"], "plan": json.loads(rows[0]["snapshot"])}


@router.delete("/meal-plans/{plan_id}", status_code=204)
def delete(plan_id: UUID, owner: str = Depends(current_owner)):
    query("DELETE FROM nutrition_plan WHERE owner=? AND id=?", [owner, str(plan_id)])


MealId = PathParam(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")


@router.put("/meals/{meal_id}", status_code=204)
def upsert_confirmed_meal(body: ConfirmedMeal, meal_id: str = MealId,
                          owner: str = Depends(current_owner)):
    """Food-photo module: call after the user confirms or corrects a meal. Safe to retry."""
    sync_confirmed_meal(owner, meal_id, body)


@router.delete("/meals/{meal_id}", status_code=204)
def delete_confirmed_meal(meal_id: str = MealId, owner: str = Depends(current_owner)):
    """Food-photo module: call when the user deletes a confirmed meal."""
    remove_confirmed_meal(owner, meal_id)


app = FastAPI(title="AI Fitness Coach｜營養菜單")
app.include_router(router)
