@echo off
REM ==========================================================================
REM  LF10-Suchportal dauerhaft auf diesem PC betreiben (kostenlos)
REM  - startet das Portal automatisch im Hintergrund (Windows-Aufgabenplanung)
REM  - gibt Port 8080 in der Firewall NUR fuer das eigene Netz und Tailscale frei
REM  - verhindert auf Wunsch den Energiesparmodus
REM  Bitte per Rechtsklick "Als Administrator ausfuehren".
REM ==========================================================================
chcp 65001 >nul
setlocal
cd /d "%~dp0.."
set "APPDIR=%CD%"

net session >nul 2>&1
if errorlevel 1 (
    echo Bitte diese Datei per Rechtsklick ^> "Als Administrator ausfuehren" starten.
    pause
    exit /b 1
)

where pythonw >nul 2>nul
if errorlevel 1 (
    echo pythonw.exe wurde nicht gefunden.
    echo Bitte Python von https://www.python.org/downloads/ installieren
    echo und dabei "Add python.exe to PATH" anhaken. Danach diese Datei erneut starten.
    pause
    exit /b 1
)
for /f "delims=" %%P in ('where pythonw') do (
    set "PYW=%%P"
    goto :python_gefunden
)
:python_gefunden
echo Python: %PYW%
echo Programmordner: %APPDIR%

echo.
echo [1/4] Benoetigte Pakete installieren ...
python -m pip install --quiet --disable-pip-version-check -r "%APPDIR%\requirements.txt"
if errorlevel 1 (
    echo Paket-Installation fehlgeschlagen - Internetverbindung pruefen.
    pause
    exit /b 1
)

echo.
echo [2/4] Wann soll das Portal starten?
echo    1 = sobald du dich an Windows anmeldest
echo    2 = beim Hochfahren des PCs, auch ohne Anmeldung (fragt einmal nach deinem Windows-Passwort)
choice /c 12 /n /m "Bitte 1 oder 2 druecken: "
set "MODUS=%ERRORLEVEL%"
set "TR=\"%PYW%\" \"%APPDIR%\portal.py\" --logdatei ausgabe\portal.log"
if "%MODUS%"=="2" goto :beim_hochfahren
schtasks /Create /F /TN "LF10-Suchportal" /SC ONLOGON /RU "%USERDOMAIN%\%USERNAME%" /IT /TR "%TR%"
goto :aufgabe_angelegt
:beim_hochfahren
echo Hinweis: Gefragt ist das Windows-Kennwort (bei Microsoft-Konto dessen Kennwort, nicht die PIN).
schtasks /Create /F /TN "LF10-Suchportal" /SC ONSTART /RU "%USERDOMAIN%\%USERNAME%" /RP * /TR "%TR%"
:aufgabe_angelegt
if errorlevel 1 (
    echo Aufgabe konnte nicht angelegt werden. Tipp: Programmordner an einen kurzen Pfad
    echo wie C:\LF10 verschieben und erneut versuchen.
    pause
    exit /b 1
)

echo.
echo [3/4] Firewall: Port 8080 nur fuer eigenes Netz und Tailscale freigeben ...
netsh advfirewall firewall delete rule name="LF10-Suchportal" >nul 2>&1
netsh advfirewall firewall add rule name="LF10-Suchportal" dir=in action=allow protocol=TCP localport=8080 remoteip=LocalSubnet,100.64.0.0/10 >nul
if errorlevel 1 (echo Firewall-Regel konnte nicht angelegt werden.) else (echo Firewall-Regel angelegt.)

echo.
echo [4/4] Energiesparen: Der PC muss eingeschaltet bleiben, damit das Portal erreichbar ist.
choice /c JN /n /m "Standby und Ruhezustand im Netzbetrieb abschalten? (J/N): "
if errorlevel 2 goto :ohne_energie
powercfg /change standby-timeout-ac 0
powercfg /change hibernate-timeout-ac 0
echo Standby und Ruhezustand im Netzbetrieb abgeschaltet.
:ohne_energie

echo.
echo Portal wird jetzt gestartet ...
schtasks /Run /TN "LF10-Suchportal" >nul
timeout /t 8 /nobreak >nul
echo.
echo Fertig. Im Browser oeffnen: http://localhost:8080
echo Beim allerersten Start steht der Einrichtungs-Link in:
echo    %APPDIR%\ausgabe\ersteinrichtung.txt
echo Protokoll: %APPDIR%\ausgabe\portal.log
if exist "%APPDIR%\ausgabe\ersteinrichtung.txt" start "" notepad "%APPDIR%\ausgabe\ersteinrichtung.txt"
pause
