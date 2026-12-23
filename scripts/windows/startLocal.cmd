@echo off
setlocal
cd /d "%~dp0..\.."
if not exist app\.venv\Scripts\python.exe (
    python install.py || exit /b 1
)
if not defined PACE_WINDOWS_LOCATION set "PACE_WINDOWS_LOCATION=1"
echo AI Fitness Coach: http://127.0.0.1:8001/
echo Map: http://127.0.0.1:8001/map.html
echo Swagger: http://127.0.0.1:8001/docs
cd /d app
.venv\Scripts\python.exe -m uvicorn backend.app:app --host 127.0.0.1 --port 8001 --no-access-log
