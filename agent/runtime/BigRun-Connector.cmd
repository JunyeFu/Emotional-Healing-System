@echo off
setlocal
set "PYTHONW=%~dp0..\local\venvs\bigrun\Scripts\pythonw.exe"
if not exist "%PYTHONW%" (
  echo BigRun environment missing. See agent/modules/acquisition/bigrun/README.md
  pause
  exit /b 1
)
start "" "%PYTHONW%" -B "%~dp0bigrun_connector.py"
