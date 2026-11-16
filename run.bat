@echo off
REM Double-click to start the nutrition app on Windows.
cd /d "%~dp0"
call .venv\Scripts\activate.bat
start "" http://localhost:8080
python -m nutrition.main
pause
