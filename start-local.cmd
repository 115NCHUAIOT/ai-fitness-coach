@echo off
setlocal
cd /d "%~dp0"
set "VENV_PY=.venv\Scripts\python.exe"
if not exist "%VENV_PY%" goto choose
"%VENV_PY%" -c "import sys; sys.exit(sys.version_info < (3, 11))"
if not errorlevel 1 goto install
echo Existing .venv is unusable. Extract this ZIP into a fresh folder.
goto failed

:choose
for %%V in (3.12 3.11 3) do (
    py -%%V -c "import sys; sys.exit(sys.version_info < (3, 11))" >nul 2>&1
    if not errorlevel 1 (
        py -%%V -m venv .venv
        if errorlevel 1 goto failed
        goto install
    )
)
python -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 (
    echo Python 3.11 or later was not found. Check python --version and py -0p.
    goto failed
)
python -m venv .venv
if errorlevel 1 goto failed

:install
"%VENV_PY%" --version
"%VENV_PY%" -m pip install -r requirements-nutrition.txt
if errorlevel 1 goto failed
set "NUTRITION_DB=sqlite"
"%VENV_PY%" -m backend.nutrition.db
if errorlevel 1 goto failed
set "DEMO_TOKEN="
for /f %%i in ('.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"') do set "DEMO_TOKEN=%%i"
if not defined DEMO_TOKEN goto failed
set NUTRITION_DEMO_TOKENS={"demo":"%DEMO_TOKEN%"}
echo Swagger: http://127.0.0.1:8000/docs
echo Paste this local token into Authorize: %DEMO_TOKEN%
"%VENV_PY%" -m uvicorn app:app --host 127.0.0.1 --port 8000
if errorlevel 1 goto failed
exit /b 0

:failed
echo Startup failed. Read the error above before closing this window.
pause
exit /b 1
