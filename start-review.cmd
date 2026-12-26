@echo off
rem T-111: double-click in Explorer to start the owner's map review (the draft maps of the review set, this PC only).
rem Away from the PC: Chrome Remote Desktop shows this PC's screen; double-click this file there (the review runs here).
powershell -NoProfile -File "%~dp0start-editor.ps1" -Review
if errorlevel 1 pause
