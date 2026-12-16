@echo off
REM Lance le mode LIVE (overlay : http://127.0.0.1:8765/overlay · admin : http://127.0.0.1:8765/admin)
cd /d %~dp0
call .venv\Scripts\activate.bat
python -m live %*
pause
