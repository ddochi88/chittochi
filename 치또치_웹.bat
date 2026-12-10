@echo off
rem chittochi web screen (Streamlit). Opens http://localhost:8501 in your browser.
rem Do not run this together with chittochi.bat (both write the same settings files).
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
  echo First run: installing required packages. Please wait...
  echo.
  call "%~dp0chittochi_setup.bat" nopause
)

".venv\Scripts\python.exe" -c "import streamlit" 2>nul || ".venv\Scripts\python.exe" -m pip install -r requirements.txt

".venv\Scripts\python.exe" -m streamlit run app.py --server.address 127.0.0.1 --server.port 8501 --browser.gatherUsageStats false
pause
