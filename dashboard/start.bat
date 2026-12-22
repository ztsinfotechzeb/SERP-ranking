@echo off
cd /d "%~dp0"
rem Short path: Windows fails on paths over 260 characters
set "VENV=%LOCALAPPDATA%\seo-dashboard"
if not exist "%VENV%\Scripts\python.exe" (
  echo First run: creating Python environment...
  py -3.12 -m venv "%VENV%"
  if errorlevel 1 (
    echo Python 3.12 not found. Run: winget install --id Python.Python.3.12 -e
    pause
    exit /b 1
  )
)
echo Installing packages. First run can take several minutes...
"%VENV%\Scripts\python.exe" -m pip install -q --disable-pip-version-check -r requirements.txt
if errorlevel 1 (
  echo Package install failed. Read the error above.
  pause
  exit /b 1
)
"%VENV%\Scripts\python.exe" -m streamlit run app.py
pause
