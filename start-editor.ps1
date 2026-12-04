# Start the map editor on this PC (local only): engine server + web page, then open the browser.
#   .\start-editor.ps1             -> the 12 bench kitchens (photos read in place from the Ruler repo)
#   .\start-editor.ps1 -Synthetic  -> a generated fake kitchen (safe for screenshots)
# Close the two windows to stop.
param([switch]$Synthetic)
$root = $PSScriptRoot
$srvArgs = "-NoExit -File `"$root\server\run.ps1`""
if ($Synthetic) { $srvArgs += " -Synthetic" }
Start-Process powershell -ArgumentList $srvArgs
Start-Process powershell -ArgumentList "-NoExit -Command `"Set-Location '$root\web'; npm run dev`""
Start-Sleep -Seconds 4
Start-Process "http://127.0.0.1:5173"
