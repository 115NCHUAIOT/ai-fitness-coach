"""DeepSeek data-window tool selection, independent of the voice response."""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from backend import auth

router = APIRouter(prefix='/api/v1/coach', tags=['資料助理'])
logger = logging.getLogger(__name__)

TOOLS = {
    'get_current_weather': '使用者要求查詢目前位置的天氣。',
    'find_nearby_facilities': '使用者要求查詢目前位置附近的公廁或便利商店等設施。',
    'show_running_assistant': '使用者想要出門跑步或規劃慢跑，開啟跑步距離與目的地引導。',
    'show_food': '使用者希望查看食物分析或飲食紀錄。',
    'show_nutrition': '使用者希望查看營養摘要或營養菜單。',
    'plan_running_route': '使用者明確要求規劃慢跑路線並提供公里數。若沒有明確距離，改用 show_running_assistant。',
    'select_running_destination': '使用者明確選擇跑步設施清單中第幾個目的地時使用，索引從一開始。',
    'calculate_food': '使用者要求估算明確食物的熱量或營養時使用；只擷取訊息中出現的食物名稱及以公克表示的重量。',
}

PARAMETERS = {
    'plan_running_route': {'distance_km': {'type': 'number', 'description': '使用者明確表示的公里數'}},
    'select_running_destination': {'index': {'type': 'integer', 'description': '使用者明確表示的清單序號，從 1 開始'}},
    'calculate_food': {'food': {'type': 'string', 'description': '使用者訊息中出現的食物名稱'},
                       'grams': {'type': 'number', 'description': '使用者明確表示的重量，單位公克；未提供則省略'}},
}


class DataRequest(BaseModel):
    text: str = Field(min_length=1, max_length=2000)
    history: list[str] = Field(default_factory=list, max_length=4)


@router.post('/data-intent')
async def data_intent(body: DataRequest, request: Request):
    if not auth.origin_allowed(request.headers.get('origin'), request.url.scheme, request.headers.get('host', '')):
        raise HTTPException(403, '請求來源無效。')
    text = body.text.strip()
    if not text:
        raise HTTPException(422, '訊息不可為空。')
    if any(not isinstance(item, str) or len(item) > 2000 for item in body.history):
        raise HTTPException(422, '對話內容格式無效。')
    key = os.environ.get('DEEPSEEK_API_KEY', '').strip()
    if not key and (key_file := os.environ.get('DEEPSEEK_API_KEY_FILE', '').strip()):
        try:
            raw = Path(key_file).read_text(encoding='utf-8').strip()
            if raw.startswith('DEEPSEEK_API_KEY='):
                raw = raw.partition('=')[2].strip().strip('"\'')
            if raw and not any(character.isspace() for character in raw):
                key = raw
        except (OSError, UnicodeError):
            pass
    if not key:
        raise HTTPException(503, '資料助理尚未設定 DeepSeek API key。')
    base = (os.environ.get('DEEPSEEK_BASE_URL', '').strip() or 'https://api.deepseek.com').rstrip('/')
    model = os.environ.get('DEEPSEEK_MODEL', '').strip() or 'deepseek-flash'
    tools = [{'type': 'function', 'function': {'name': name, 'description': description,
              'parameters': {'type': 'object', 'properties': PARAMETERS.get(name, {}),
                             'additionalProperties': False}}}
             for name, description in TOOLS.items()]
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            response = await client.post(base + '/chat/completions',
                headers={'Authorization': f'Bearer {key}'}, json={
                    'model': model, 'temperature': 0, 'max_tokens': 300,
                    'messages': [{'role': 'system', 'content': (
                        '你是資料視窗的工具選擇器，不是聊天回覆者。僅在使用者明確要求時呼叫提供的工具。'
                        '無關的一般對話、被否定的要求、引用詞彙都不要呼叫工具。'
                        '不要猜測位置、距離、天氣、飲食或查詢結果；不要執行任何資料寫入。'
                        '可參考先前訊息的上下文，但最後一則使用者訊息與其中的食物、距離和更正永遠優先；不得沿用另一種食物的重量。'
                        '可同時選擇多個適用工具；只回傳工具呼叫或空回覆。')},
                        {'role': 'user', 'content': (('先前訊息（僅供上下文參考）：\n' + '\n'.join(body.history) +
                            '\n\n本次使用者訊息（以此為優先）：\n') if body.history else '') + text}],
                    'tools': tools, 'tool_choice': 'auto',
                })
            response.raise_for_status()
            message = response.json()['choices'][0]['message']
        calls = message.get('tool_calls') or []
        if not isinstance(calls, list):
            raise ValueError('invalid tool calls')
        selected = []
        tool_arguments = {}
        for call in calls[:8]:
            function = call.get('function', {})
            name = function.get('name')
            arguments = json.loads(function.get('arguments') or '{}')
            if name not in TOOLS or name in selected or not isinstance(arguments, dict):
                continue
            properties = PARAMETERS.get(name, {})
            if any(key not in properties for key in arguments):
                continue
            if name == 'calculate_food' and (not isinstance(arguments.get('food'), str) or not 1 <= len(arguments['food']) <= 64):
                continue
            if name == 'plan_running_route' and (type(arguments.get('distance_km')) not in (int, float) or not 0.5 <= arguments['distance_km'] <= 21.1):
                continue
            if name == 'select_running_destination' and (type(arguments.get('index')) is not int or not 1 <= arguments['index'] <= 500):
                continue
            if name == 'calculate_food' and 'grams' in arguments and (type(arguments['grams']) not in (int, float) or not 0 < arguments['grams'] <= 10000):
                continue
            selected.append(name)
            if arguments:
                tool_arguments[name] = arguments
        return {'tools': selected, **({'tool_arguments': tool_arguments} if tool_arguments else {})}
    except (httpx.HTTPError, KeyError, IndexError, TypeError, ValueError, AttributeError) as exc:
        status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else None
        logger.warning('DeepSeek data selection failed: %s status=%s', type(exc).__name__, status)
        raise HTTPException(503, '資料助理暫時無法連線或回傳格式有誤。') from exc
