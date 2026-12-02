@echo off
setlocal
set "ATLAS_PYTHON=%~dp0runtime\python\python.exe"
if not exist "%ATLAS_PYTHON%" exit /b 1
echo K.V.A.S.I.R: http://127.0.0.1:8776
echo Keep this window open while using the app. Press Ctrl+C to stop.
"%ATLAS_PYTHON%" -B "%~dp0run_explorer.py" %*
if errorlevel 1 (
    echo K.V.A.S.I.R could not start. See the error above.
    pause
    exit /b 1
)
