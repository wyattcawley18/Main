@echo off
REM Start Atlas Terminal (Windows). Usage: start.bat [--no-browser] [--port N] [--rebuild] [--dev]
setlocal
cd /d "%~dp0"

REM Prefer the Python launcher (py), fall back to python on PATH.
where py >nul 2>nul
if %ERRORLEVEL%==0 (
  py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
  if not errorlevel 1 (
    py -3 run.py %*
    goto :end
  )
)
where python >nul 2>nul
if %ERRORLEVEL%==0 (
  python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>nul
  if not errorlevel 1 (
    python run.py %*
    goto :end
  )
)
echo Python 3.11+ was not found. Install it from https://www.python.org/downloads/ (tick "Add python.exe to PATH").
pause
exit /b 1

:end
endlocal
