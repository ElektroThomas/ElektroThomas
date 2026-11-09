@echo off
REM LF10-Suchportal starten (Windows) - Doppelklick genuegt.
REM Danach im Browser: http://localhost:8080  (im Netzwerk: http://<PC-Name>:8080)
chcp 65001 >nul
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
    echo Python wurde nicht gefunden.
    echo Bitte von https://www.python.org/downloads/ installieren
    echo und dabei "Add python.exe to PATH" anhaken.
    pause
    exit /b 1
)

python -m pip install --quiet --disable-pip-version-check -r requirements.txt
python portal.py %*
pause
