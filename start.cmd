@echo off
setlocal
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe (
    py -3 -m venv .venv || goto fail
    .venv\Scripts\python.exe -m pip install -r requirements.txt || goto fail
)
.venv\Scripts\python.exe launch.py %*
if errorlevel 1 goto fail
exit /b 0
:fail
echo Startup failed. Check Python and README.md.
pause
exit /b 1
