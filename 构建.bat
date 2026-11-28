@echo off
rem One-click build wrapper. All logic lives in tools\build.py
rem (bat files mangle non-ASCII paths, so keep this file ASCII-only).
setlocal
cd /d "%~dp0"

set "PY=%USERPROFILE%\.workbuddy\binaries\python\envs\default\Scripts\python.exe"

if not exist "%PY%" (
    echo [ERROR] Python venv not found:
    echo         %PY%
    echo         Install PySide6 there, or edit the PY variable.
    exit /b 1
)

"%PY%" tools\build.py %*
exit /b %ERRORLEVEL%
