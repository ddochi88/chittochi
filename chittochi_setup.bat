@echo off
rem First-time setup: create the virtual environment and install packages.
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo Creating virtual environment...
  py -3 -m venv .venv 2>nul || python -m venv .venv
)
if not exist ".venv\Scripts\python.exe" (
  echo.
  echo Python not found. Install Python 3.12 or newer from https://www.python.org
  echo and check "Add python.exe to PATH" during install, then run this again.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
echo.
echo Setup complete.
if /i not "%~1"=="nopause" pause
