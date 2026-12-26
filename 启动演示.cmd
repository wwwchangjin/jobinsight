@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONNOUSERSITE=1"
set "PYTHONDONTWRITEBYTECODE=1"
set "PYTHONPATH="
set "PYTHONHOME="
set "JI_PYTHON=.venv\Scripts\python.exe"
if exist "runtime\python.exe" set "JI_PYTHON=runtime\python.exe"
if not exist "%JI_PYTHON%" (
  echo Python environment missing. Follow the setup steps in README.md.
  pause
  exit /b 1
)
if not exist frontend\dist\index.html (
  pushd frontend
  call npm.cmd run build
  if errorlevel 1 (
    popd
    pause
    exit /b 1
  )
  popd
)
"%JI_PYTHON%" scripts\run_local.py --showcase
if errorlevel 1 pause
