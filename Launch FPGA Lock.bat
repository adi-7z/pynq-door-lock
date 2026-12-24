@echo off
cd /d "%~dp0"
set "PYTHON_EXE=%LOCALAPPDATA%\PBLTools\door-lock-web\Scripts\python.exe"
if not exist "%PYTHON_EXE%" (
    echo Run Setup Door Lock.bat first.
    pause
    exit /b 1
)
"%PYTHON_EXE%" -m streamlit run voice/web_app.py --server.address 127.0.0.1 --server.port 8518 --browser.gatherUsageStats false -- --board
if errorlevel 1 pause
