@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if not exist "data" mkdir "data"
where pythonw >nul 2>nul
if errorlevel 1 (
    echo Voice AI necesita Python o el instalador de Windows.
    pause
    exit /b 1
)
start "Voice AI" pythonw -B "%~dp0main.py" 1>>"data\inicio.log" 2>&1
