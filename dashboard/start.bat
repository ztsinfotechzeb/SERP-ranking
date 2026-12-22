@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo First run: creating Python environment...
  py -3.12 -m venv .venv
  if errorlevel 1 (
    echo Python 3.12 not found. Run: winget install --id Python.Python.3.12 -e
    pause
    exit /b 1
  )
)
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Package install failed. Check internet connection and retry.
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m streamlit run app.py
pause
