@echo off
setlocal
cd /d "%~dp0"
title HAQAK

echo.
echo   HAQAK - Financial Rights Agent
echo   ==============================
echo.

rem ---- 1. Find Python 3.12+ ------------------------------------------------
set "PY="
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)" >nul 2>&1 && set "PY=py -3"
if not defined PY (
  python -c "import sys; sys.exit(0 if sys.version_info >= (3,12) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
  echo   [X] Python 3.12 or newer was not found.
  echo.
  echo       Download it from:  https://www.python.org/downloads/
  echo       During setup, TICK "Add python.exe to PATH", then run start.bat again.
  echo.
  echo.
  pause
  exit /b 1
)

rem ---- 2. Create the virtual environment (first run only) ------------------
if not exist ".venv\Scripts\python.exe" (
  echo   [1/3] Creating the virtual environment .venv ...
  %PY% -m venv .venv
  if errorlevel 1 goto :fail
)

rem ---- 3. Install the pinned requirements (first run only) -----------------
if not exist ".venv\.haqak_installed" (
  echo   [2/3] Installing requirements - first run only, this can take a few minutes ...
  ".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
  ".venv\Scripts\python.exe" -m pip install -r requirements-lock.txt
  if errorlevel 1 goto :fail
  echo ok> ".venv\.haqak_installed"
)

rem ---- 4. Run (the browser opens by itself when the server is ready) -------
echo   [3/3] Starting HAQAK at http://127.0.0.1:8000  - close this window or press Ctrl+C to stop.
echo.
".venv\Scripts\python.exe" run.py %*
if errorlevel 1 goto :fail
exit /b 0

:fail
echo.
echo   [X] Something went wrong. See the message above and the "Troubleshooting" section in README.md.
echo       If port 8000 is busy, run:  start.bat --port 8080
echo.
pause
exit /b 1
