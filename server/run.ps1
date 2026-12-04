# Start the local editor server on this PC only (127.0.0.1:8765).
#   .\run.ps1             -> the 12 bench kitchens from C:\DIR\AIDIR\Ruler (photos read in place)
#   .\run.ps1 -Synthetic  -> the generated fake kitchen (make_synthetic.py), safe for screenshots
param([switch]$Synthetic)
Set-Location $PSScriptRoot
if ($Synthetic) { $env:RULER_DIR = (Resolve-Path "..\data\synthetic-ruler").Path; $env:RULER_APP_DATA = (Resolve-Path "..\data").Path + "\synthetic-edits" }
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port 8765
