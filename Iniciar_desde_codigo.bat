@echo off
REM Plan B: corre el programa sin compilar (necesita Python 3.11 instalado).
cd /d "%~dp0"
where python >nul 2>&1 || (echo Instala Python 3.11 desde python.org y marca "Add to PATH". & pause & exit /b 1)
where ffmpeg >nul 2>&1 || (echo Falta FFmpeg. Instalalo con: winget install Gyan.FFmpeg  ^(y volve a abrir esta ventana^) & pause & exit /b 1)
if not exist .venv ( python -m venv .venv )
call .venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt
python run.py
pause
