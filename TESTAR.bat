@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist .venv\Scripts\python.exe goto pronto
py -3 -m venv .venv 2>nul || python -m venv .venv
if not exist .venv\Scripts\python.exe goto sempython
:pronto
.venv\Scripts\python.exe -m pip install -q -r requirements.txt
if errorlevel 1 goto falhou
.venv\Scripts\python.exe testar.py
pause
exit /b
:sempython
echo Python nao encontrado. Instale em https://www.python.org/downloads/ marcando "Add python.exe to PATH".
pause
exit /b
:falhou
echo Nao consegui instalar os componentes. Confira a internet e tente de novo.
pause
