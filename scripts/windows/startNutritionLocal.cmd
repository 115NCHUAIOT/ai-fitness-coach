@echo off
setlocal
cd /d "%~dp0..\.."
if not exist app\.venv\Scripts\python.exe (
    python install.py || exit /b 1
)
cd /d app
set "VENV_PY=.venv\Scripts\python.exe"
set "NUTRITION_DB=sqlite"
set "NUTRITION_SQLITE_PATH=data\nutrition.db"
"%VENV_PY%" -m backend.nutrtion.nutritionCore.db || exit /b 1
set "DEMO_TOKEN="
for /f %%i in ('.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"') do set "DEMO_TOKEN=%%i"
if not defined DEMO_TOKEN exit /b 1
set NUTRITION_DEMO_TOKENS={"demo":"%DEMO_TOKEN%"}
echo Swagger: http://127.0.0.1:8000/docs
echo Paste this local token into Authorize: %DEMO_TOKEN%
"%VENV_PY%" -m uvicorn backend.nutrtion.app:app --host 127.0.0.1 --port 8000
