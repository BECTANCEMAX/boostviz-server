@echo off
REM Genere une video pour chaque nouvelle musique de input\  (arguments transmis : --color, --drop, ...)
cd /d %~dp0
call .venv\Scripts\activate.bat
python generate.py %*
pause
