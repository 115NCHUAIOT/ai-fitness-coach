@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    python -m venv .venv || exit /b 1
)
.venv\Scripts\python.exe -m pip install -r requirements.txt || exit /b 1
if not defined PACE_WINDOWS_LOCATION set "PACE_WINDOWS_LOCATION=1"
echo Map: http://127.0.0.1:8001/
echo Swagger: http://127.0.0.1:8001/docs
.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8001 --no-access-log
