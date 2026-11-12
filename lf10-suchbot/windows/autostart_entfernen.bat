@echo off
REM Automatischen Start und Firewall-Freigabe des LF10-Suchportals entfernen.
REM Bitte per Rechtsklick "Als Administrator ausfuehren". Daten in "ausgabe" bleiben erhalten.
chcp 65001 >nul
schtasks /End /TN "LF10-Suchportal" >nul 2>&1
schtasks /Delete /F /TN "LF10-Suchportal"
netsh advfirewall firewall delete rule name="LF10-Suchportal"
echo Fertig.
pause
