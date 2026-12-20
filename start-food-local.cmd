@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
    python -m venv .venv || exit /b 1
)
.venv\Scripts\python.exe -m pip install -r requirements-food.txt || exit /b 1
echo Diet Page: http://127.0.0.1:8002/food.html
echo Swagger UI: http://127.0.0.1:8002/docs
echo Demo accounts: yunrou / demo-password-yunrou  (Bearer: demo-token-yunrou)
.venv\Scripts\python.exe -m uvicorn food_app:app --host 127.0.0.1 --port 8002 --no-access-log
