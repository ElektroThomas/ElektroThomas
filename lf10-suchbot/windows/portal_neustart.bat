@echo off
REM LF10-Suchportal neu starten (z. B. nach Aenderungen an config.yaml).
chcp 65001 >nul
schtasks /End /TN "LF10-Suchportal" >nul 2>&1
timeout /t 3 /nobreak >nul
schtasks /Run /TN "LF10-Suchportal"
if errorlevel 1 (
    echo Die Aufgabe "LF10-Suchportal" gibt es noch nicht - zuerst autostart_einrichten.bat ausfuehren.
) else (
    echo Portal wird neu gestartet. In ein paar Sekunden erreichbar: http://localhost:8080
)
pause
