@echo off
rem ---------------------------------------------------------------------------
rem  HR CV Screener - one-command start (Windows)
rem  Creates a virtual environment, installs requirements, initialises the
rem  database and starts the app at http://127.0.0.1:5000
rem  Optional: set VENV_DIR to keep the venv elsewhere (e.g. outside OneDrive).
rem ---------------------------------------------------------------------------
setlocal EnableExtensions EnableDelayedExpansion
cd /d "%~dp0"

if not defined VENV_DIR set "VENV_DIR=%~dp0venv"
set "VPY=%VENV_DIR%\Scripts\python.exe"

if exist "%VPY%" goto :have_venv

rem --- find Python 3.11+ ------------------------------------------------------
set "PY="
for %%V in (3.11 3.12 3.13) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>nul && set "PY=py -%%V"
    )
)
if not defined PY (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul && set "PY=python"
)
if not defined PY (
    echo [ERROR] Python 3.11 or newer was not found. Install it from https://www.python.org/downloads/
    goto :fail
)
echo Creating virtual environment...
%PY% -m venv "%VENV_DIR%"
if errorlevel 1 goto :fail

:have_venv
rem --- install requirements only when requirements.txt changed -----------------
fc /b "requirements.txt" "%VENV_DIR%\requirements.installed" >nul 2>nul
if not errorlevel 1 goto :deps_ok
echo Installing requirements (first run can take several minutes)...
"%VPY%" -m pip install --upgrade pip >nul
"%VPY%" -m pip install --default-timeout 120 -r requirements.txt
if errorlevel 1 goto :fail
copy /y "requirements.txt" "%VENV_DIR%\requirements.installed" >nul

:deps_ok
"%VPY%" manage.py init
if errorlevel 1 goto :fail
"%VPY%" manage.py fetch-tessdata
if errorlevel 1 echo [WARN] Tesseract language data could not be prepared - see README "OCR setup".
"%VPY%" manage.py download-models
if errorlevel 1 echo [WARN] Embedding model not downloaded - the Local model provider stays unavailable until it is.

echo.
echo Starting HR CV Screener (default address http://127.0.0.1:5000, set PORT/HOST in .env to change it)
"%VPY%" run.py
goto :eof

:fail
echo.
echo [ERROR] Setup failed. See the messages above.
pause
exit /b 1
