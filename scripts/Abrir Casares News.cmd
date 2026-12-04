@echo off
setlocal
where python.exe >nul 2>&1
if errorlevel 1 (
  echo Se necesita Python 3.12 o posterior.
  pause
  exit /b 1
)
if exist "%~dp0launch.py" (
  python "%~dp0launch.py"
) else (
  python "%~dp0scripts\launch.py"
)
if errorlevel 1 pause
