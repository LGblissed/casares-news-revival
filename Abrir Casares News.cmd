@echo off
setlocal
where python.exe >nul 2>&1
if errorlevel 1 (
  echo Se necesita Python 3.12 o posterior. Lee START_HERE.md.
  pause
  exit /b 1
)
python "%~dp0launch.py"
if errorlevel 1 pause
