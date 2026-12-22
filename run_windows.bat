@echo off
setlocal
cd /d "%~dp0"
echo ==========================================
echo Research Engine - Windows Launcher
echo ==========================================
echo.
echo If Windows already has a working system proxy, leave this blank.
echo Otherwise enter your own valid HTTP(S) or SOCKS5 proxy URL.
echo Example: http://127.0.0.1:7890
echo Example: socks5h://127.0.0.1:1080
set /p APP_PROXY=Proxy URL (leave blank for Windows system settings): 
if not "%APP_PROXY%"=="" (
  set OUTBOUND_PROXY=%APP_PROXY%
  set YOUTUBE_PROXY=%APP_PROXY%
)
if not exist ".venv\Scripts\python.exe" (
  echo Creating Python environment...
  py -3 -m venv .venv
)
echo Installing/updating requirements...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
echo.
echo Starting server...
".venv\Scripts\python.exe" app.py
pause
