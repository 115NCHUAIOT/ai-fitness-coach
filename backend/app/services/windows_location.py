"""Opt-in Windows desktop location. Never expose the server's location to remote clients."""

import asyncio
import os
import subprocess
import sys
import time
from base64 import b64encode

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/device", include_in_schema=False)
slots = asyncio.Semaphore(1)

# Script is constant and accepts no user input. WinRT respects Windows location permissions.
SCRIPT = """
$ErrorActionPreference="Stop"
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Devices.Geolocation.Geolocator,Windows.Devices.Geolocation,ContentType=WindowsRuntime]
$null=[Windows.Devices.Geolocation.Geoposition,Windows.Devices.Geolocation,ContentType=WindowsRuntime]
$geo=[Windows.Devices.Geolocation.Geolocator]::new()
$geo.DesiredAccuracyInMeters=20
$op=$geo.GetGeopositionAsync([TimeSpan]::FromSeconds(15),[TimeSpan]::FromSeconds(20))
$method=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq "AsTask" -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -like "IAsyncOperation?1"} | Select-Object -First 1)
$task=$method.MakeGenericMethod([Windows.Devices.Geolocation.Geoposition]).Invoke($null,@($op))
$coord=$task.GetAwaiter().GetResult().Coordinate
if (-not $coord) {exit 1}
@{
 latitude=$coord.Point.Position.Latitude
 longitude=$coord.Point.Position.Longitude
 accuracy=$coord.Accuracy
 timestamp=$coord.Timestamp.ToUnixTimeMilliseconds()
} | ConvertTo-Json -Compress
"""


class Fix(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False, extra="forbid")
    latitude: float = Field(ge=-85, le=85)
    longitude: float = Field(ge=-180, le=180)
    accuracy: float = Field(gt=0)
    timestamp: int


def available(request: Request):
    server = request.scope.get("server")
    return bool(
        sys.platform == "win32"
        and os.getenv("PACE_WINDOWS_LOCATION") == "1"
        and request.client
        and request.client.host == "127.0.0.1"
        and server
        and server[0] == "127.0.0.1"
        and request.headers.get("host")
        in {f"127.0.0.1:{server[1]}", f"localhost:{server[1]}"}
        and not any(
            k in request.headers
            for k in ("forwarded", "x-forwarded-for", "x-forwarded-host", "x-real-ip")
        )
    )


async def read_device():
    encoded = b64encode(SCRIPT.encode("utf-16-le")).decode("ascii")
    async with asyncio.timeout(26), slots:
        proc = await asyncio.create_subprocess_exec(
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-EncodedCommand",
            encoded,
            creationflags=subprocess.CREATE_NO_WINDOW,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            raw, _ = await proc.communicate()
            if proc.returncode:
                raise ValueError
            return Fix.model_validate_json(raw)
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()


@router.get("/location")
def capability(request: Request):
    return {"windows": available(request)}


@router.post("/location")
async def once(request: Request):
    if not available(request):
        raise HTTPException(404, "此功能只限 Windows 本機版。")
    if (
        request.headers.get("origin") != f"http://{request.headers['host']}"
        or request.headers.get("sec-fetch-site") != "same-origin"
        or request.headers.get("x-pace-location") != "once"
    ):
        raise HTTPException(403, "請從本機地圖發起定位。")
    if slots.locked():
        raise HTTPException(429, "正在取得位置，請稍候。")
    try:
        fix = await read_device()
        if not -30_000 <= time.time() * 1000 - fix.timestamp <= 300_000:
            raise ValueError
        return fix
    except (OSError, ValueError, TimeoutError, NotImplementedError):
        raise HTTPException(
            503, "Windows 無法取得近期位置。請確認定位服務和 Wi-Fi，或使用地圖選點。"
        ) from None
