@echo off
setlocal
cd /d "%~dp0..\.."
if not exist app\.venv\Scripts\python.exe (
    python install.py || exit /b 1
)
echo Diet Page: http://127.0.0.1:8002/food.html
echo Swagger UI: http://127.0.0.1:8002/docs
echo Demo accounts: yunrou / demo-password-yunrou  (Bearer: demo-token-yunrou)
cd /d app
.venv\Scripts\python.exe -m uvicorn backend.foodApp:app --host 127.0.0.1 --port 8002 --no-access-log
