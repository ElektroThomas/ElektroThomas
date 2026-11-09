@echo off
REM LF10-Suchbot starten (Windows) - Doppelklick genuegt.
REM Optionen werden durchgereicht, z. B.: start_suchbot.bat --demo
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
python suchbot.py %*

if exist "ausgabe\demo\bericht.html" if "%~1"=="--demo" start "" "ausgabe\demo\bericht.html"
if not "%~1"=="--demo" if exist "ausgabe\bericht.html" start "" "ausgabe\bericht.html"
pause
