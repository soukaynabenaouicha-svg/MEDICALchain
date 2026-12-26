@echo off
cd /d "%~dp0"
where python >nul 2>nul && (set PY=python) || (set PY=py)
%PY% -m pip install -q -r requirements.txt
%PY% -m medchain.app.web
pause
