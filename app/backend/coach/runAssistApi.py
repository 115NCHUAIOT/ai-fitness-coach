"""Authenticated main-app bridge to the read-only running MCP tool."""
from __future__ import annotations

import os
from pathlib import Path
import sys

import anyio
from fastapi import APIRouter, HTTPException
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from backend.openStreet.services.dynamic import RunRequest

router = APIRouter(prefix='/api/v1/coach', tags=['跑步引導'])
APP_ROOT = Path(__file__).resolve().parents[2]


@router.post('/running-facilities')
async def running_facilities(body: RunRequest):
    keys = ('PATH', 'GEOAPIFY_API_KEY', 'MOENV_API_KEY', 'HTTPS_PROXY', 'HTTP_PROXY',
            'NO_PROXY', 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'HOME')
    env = {key: os.environ[key] for key in keys if key in os.environ}
    env['PYTHONPATH'] = os.pathsep.join([str(APP_ROOT), *(p for p in sys.path if p)])
    process = StdioServerParameters(command=sys.executable, cwd=str(APP_ROOT),
                                    args=['-m', 'backend.coach.runAssistMcp'], env=env)
    try:
        with anyio.fail_after(35):
            async with stdio_client(process) as streams, ClientSession(*streams) as session:
                await session.initialize()
                result = await session.call_tool('preview_running_facilities', body.model_dump())
                if result.isError or result.structuredContent is None:
                    raise ValueError('MCP returned no usable result')
                return result.structuredContent
    except TimeoutError as exc:
        raise HTTPException(504, '跑步資料查詢逾時，請稍後重試。') from exc
    except Exception as exc:
        raise HTTPException(503, '跑步資料暫時無法取得，請稍後再試。') from exc
