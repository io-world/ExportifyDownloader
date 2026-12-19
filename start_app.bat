@echo off
setlocal enableextensions
title Playlist Downloader
cd /d "%~dp0"

set "PYTHON=%~dp0.venv\Scripts\python.exe"
if not exist "%PYTHON%" (
    echo ERROR: Virtual environment not found at "%PYTHON%"
    pause
    exit /b 1
)

"%PYTHON%" -c "import fastapi, uvicorn, psycopg" 2>nul
if errorlevel 1 (
    echo Installing the app's Python packages...
    "%PYTHON%" -m pip install fastapi uvicorn "psycopg[binary]"
    if errorlevel 1 goto :failed
)

"%PYTHON%" -m exportify_downloader.core.postgres setup
if errorlevel 1 goto :failed

if exist "frontend\dist\index.html" goto :start

echo Building the app. This only happens the first time...
where npm >nul 2>nul
if errorlevel 1 (
    echo ERROR: Node.js was not found. Install the LTS version from https://nodejs.org
    goto :failed
)
pushd frontend
call npm ci
if errorlevel 1 (popd & goto :failed)
call npm run build
if errorlevel 1 (popd & goto :failed)
popd

:start
"%PYTHON%" -m exportify_downloader.web.app %*
if errorlevel 1 goto :failed
exit /b 0

:failed
echo.
echo The app stopped. See the message above.
pause
exit /b 1
