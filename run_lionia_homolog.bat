@echo off
cd /d "%~dp0"
set LIONIA_ENV=homolog
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" main.py --env homolog
) else (
    .venv\Scripts\python.exe main.py --env homolog
)
