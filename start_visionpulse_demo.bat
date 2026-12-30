@echo off
setlocal
cd /d "%~dp0"

if /i "%~1"=="api" goto api
if /i "%~1"=="frontend" goto frontend

if not exist ".venv\Scripts\python.exe" (
    echo Python environment was not found at .venv\Scripts\python.exe
    pause
    exit /b 1
)
if not exist "frontend\node_modules\.bin\vite.cmd" (
    echo Frontend dependencies are missing. Run npm.cmd install in the frontend folder first.
    pause
    exit /b 1
)

set "VISIONPULSE_DATA_DIR=%~dp0demo_data"
set "VISIONPULSE_DEMO_MODE=1"
set "VISIONPULSE_AUTH_DISABLED=1"
".venv\Scripts\python.exe" seed_demo.py
if errorlevel 1 (
    echo Could not prepare the demo data.
    pause
    exit /b 1
)

start "VisionPulse API" cmd /k ""%~f0" api"
start "VisionPulse React" cmd /k ""%~f0" frontend"
timeout /t 4 /nobreak >nul
start "" "http://127.0.0.1:5173"
echo VisionPulse demo started. Keep both server windows open during the presentation.
endlocal & exit /b 0

:api
"%~dp0.venv\Scripts\python.exe" -m uvicorn app:app --host 127.0.0.1 --port 8000
exit /b %errorlevel%

:frontend
cd /d "%~dp0frontend"
npm.cmd run dev -- --host 127.0.0.1
exit /b %errorlevel%
