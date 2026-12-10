@echo off
rem Opens a Chrome that chittochi can attach to ("My Chrome" connect mode).
rem Since Chrome 136, the debug port does not open on the default profile,
rem so this Chrome uses its own profile folder. Log in to shops here once; it is kept.
rem The port listens on this PC only (127.0.0.1:9222).

set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" set "CHROME=%LocalAppData%\Google\Chrome\Application\chrome.exe"
if not exist "%CHROME%" (
  echo [Error] Chrome was not found.
  pause
  exit /b 1
)

start "" "%CHROME%" --remote-debugging-port=9222 --remote-debugging-address=127.0.0.1 --user-data-dir="%LocalAppData%\chittochi_mychrome" --no-first-run https://kream.co.kr/
