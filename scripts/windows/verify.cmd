@echo off
rem A2A Lab - Windows verification: unit tests, integration tests, end-to-end self-check
rem Usage:  scripts\windows\verify.cmd            (Mock LLM, offline)
rem         scripts\windows\verify.cmd --azure    (self-check with the Azure OpenAI values in .env)
setlocal
cd /d "%~dp0..\.."
set "PY=.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo .venv not found. Run scripts\windows\setup.cmd first.
  exit /b 1
)
set "PYTHONUTF8=1"
set "FAIL="

echo.
echo === 1/3  Unit tests: in-process, no ports, Mock LLM ===
"%PY%" -m pytest -q || set "FAIL=1"

echo.
echo === 2/3  Integration tests: real processes and TCP ports 9100-9105 ===
"%PY%" -m pytest -q -m integration || set "FAIL=1"

echo.
echo === 3/3  Self-check: A2A principles, orchestration, attach your own agent ===
"%PY%" -m a2a_lab.selfcheck %* || set "FAIL=1"

echo.
if defined FAIL (
  echo SOME CHECKS FAILED - see the messages above. Port problems: "%PY%" -m a2a_lab.selfcheck --ports
  exit /b 1
)
echo ALL CHECKS PASSED
exit /b 0
