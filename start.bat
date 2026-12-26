@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto libraries

echo First run: setting up the Python environment...
py -3 -m venv .venv 2>nul
if not exist ".venv\Scripts\python.exe" python -m venv .venv 2>nul
if exist ".venv\Scripts\python.exe" goto libraries
echo.
echo Python not found. Install it from https://www.python.org/downloads/
echo and then open this file again.
goto error

:libraries
".venv\Scripts\python.exe" -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 (
  echo This program needs Python 3.11 or later. Install it from https://www.python.org/downloads/
  echo then delete the .venv folder and open this file again.
  goto error
)
fc /b requirements.txt ".venv\installed.txt" >nul 2>&1
if not errorlevel 1 goto launch
echo Installing libraries...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt
if errorlevel 1 goto error
copy /y requirements.txt ".venv\installed.txt" >nul

:launch
".venv\Scripts\python.exe" meross_rgb_cycle.py %*
if errorlevel 1 goto error
exit /b 0

:error
echo.
echo Something went wrong: see the message above.
pause
exit /b 1
