@echo off
rem T-111: double-click in Explorer to start the owner's map review (the 12 draft maps, this PC only).
powershell -NoProfile -File "%~dp0start-editor.ps1" -Review
if errorlevel 1 pause
