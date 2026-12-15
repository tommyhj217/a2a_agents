@echo off
rem A2A Lab - start 5 agents + orchestrator (dashboard http://127.0.0.1:9100). Ctrl+C to stop.
setlocal
cd /d "%~dp0..\.."
if not exist ".venv\Scripts\python.exe" (
  echo .venv not found. Run scripts\windows\setup.cmd first.
  exit /b 1
)
set "PYTHONUTF8=1"
".venv\Scripts\python.exe" -m a2a_lab.launcher %*
