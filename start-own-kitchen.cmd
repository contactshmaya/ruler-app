@echo off
rem Double-click in Explorer to open the map editor on the owner's own kitchen (data\own-kitchen).
powershell -NoProfile -File "%~dp0start-editor.ps1" -Own
