@echo off
rem Starts the Drawing Parts Inspector and opens it in your browser. Close this window to stop it.
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" -X utf8 app\run.py %*
) else (
  python -X utf8 app\run.py %*
)
pause
