@echo off
cd /d "%~dp0"

rem Auto-install on the first run if the environment is missing.
if not exist ".venv\Scripts\pythonw.exe" (
  echo First run: installing required packages. Please wait...
  echo.
  call "%~dp0chittochi_setup.bat" nopause
)

if not exist ".venv\Scripts\pythonw.exe" (
  echo.
  echo [Error] Setup did not finish. Check the messages above and run again.
  pause
  exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" ui.py
