@echo off
rem A2A Lab - Windows setup: creates .venv, installs packages, creates .env
rem Usage (cmd or PowerShell, from anywhere):  scripts\windows\setup.cmd
setlocal
cd /d "%~dp0..\.."

set "PY=python"
where py >nul 2>nul && set "PY=py -3"

if not exist ".venv\Scripts\python.exe" (
  echo [1/3] Creating virtual environment .venv with: %PY%
  %PY% -m venv .venv || goto :err
) else (
  echo [1/3] .venv already exists
)

echo [2/3] Installing packages from requirements.txt
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q --upgrade pip
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -r requirements.txt || goto :err

if not exist ".env" (
  copy ".env.example" ".env" >nul
  echo [3/3] Created .env  - leave Azure values empty to use the offline Mock LLM
) else (
  echo [3/3] .env already exists
)

".venv\Scripts\python.exe" -c "import sys; assert sys.version_info >= (3, 11), 'Python 3.11+ required, found ' + sys.version" || goto :err
echo.
echo Setup done. Next:  scripts\windows\verify.cmd
exit /b 0

:err
echo.
echo Setup FAILED. Install Python 3.11+ from https://www.python.org/downloads/ (check "Add python.exe to PATH") and retry.
exit /b 1
