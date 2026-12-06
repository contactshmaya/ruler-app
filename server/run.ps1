# Start the local editor server on this PC only.
#   .\run.ps1             -> the 12 bench kitchens from C:\DIR\AIDIR\Ruler (photos read in place), port 8765
#   .\run.ps1 -Synthetic  -> the generated fake kitchen (make_synthetic.py), safe for screenshots, port 8765
#   .\run.ps1 -Own        -> the owner's own kitchen (data\own-kitchen, git-ignored), port 8767, next to the bench
param([switch]$Synthetic, [switch]$Own)
Set-Location $PSScriptRoot
$port = 8765
if ($Synthetic) { $env:RULER_DIR = (Resolve-Path "..\data\synthetic-ruler").Path; $env:RULER_APP_DATA = (Resolve-Path "..\data").Path + "\synthetic-edits" }
if ($Own) { $env:RULER_DIR = (Resolve-Path "..\data\own-kitchen").Path; $env:RULER_APP_DATA = (Resolve-Path "..\data").Path + "\own-kitchen-edits"; $port = 8767 }
.\.venv\Scripts\python.exe -m uvicorn app:app --host 127.0.0.1 --port $port
