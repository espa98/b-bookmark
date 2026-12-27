@echo off
cd /d "%~dp0"
set PYTHONUTF8=1
chcp 65001 >nul
if not exist .venv\Scripts\python.exe python -m venv .venv || goto end
.venv\Scripts\python.exe -m pip install --disable-pip-version-check -q -r requirements.txt || goto end
.venv\Scripts\python.exe run.py
:end
pause
