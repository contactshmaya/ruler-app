# Start the local editor server on this PC only, port 8765.
#   .\run.ps1             -> opens the folder (set) used last; Browse in the editor opens any other (D-84)
#   .\run.ps1 -Synthetic  -> the generated fake kitchen (make_synthetic.py), safe for screenshots; its own recent list
param([switch]$Synthetic)
Set-Location $PSScriptRoot
if ($Synthetic) { $env:RULER_SET = (Resolve-Path "..\data\synthetic-ruler").Path; $env:RULER_APP_DATA = (Resolve-Path "..\data").Path + "\synthetic-edits" }
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8765
