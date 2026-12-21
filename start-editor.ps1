# Start the map editor on this PC (local only): engine server + web page, then open the browser.
#   .\start-editor.ps1             -> the folder used last; the Folder button in the editor opens any other (D-84)
#   .\start-editor.ps1 -Synthetic  -> a generated fake kitchen (safe for screenshots)
# Already running? Then it only opens the browser (clicking twice is harmless).
# Best started by double-clicking start-editor.cmd in Explorer: then the two server windows
# don't depend on the Claude app (if the app closes or updates, servers started from its terminal close with it).
# Close the two server windows to stop.
param([switch]$Synthetic)
$root = $PSScriptRoot
$api = 8765; $web = 5173

function Test-Port([int]$port) {
    [bool](Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort $port -State Listen -ErrorAction SilentlyContinue)
}

if (Test-Port $api) {
    Write-Host "Engine server already running (127.0.0.1:$api)."
} else {
    $srvArgs = "-NoExit -File `"$root\server\run.ps1`""
    if ($Synthetic) { $srvArgs += " -Synthetic" }
    Start-Process powershell -ArgumentList $srvArgs
}
if (Test-Port $web) {
    Write-Host "Web page server already running (127.0.0.1:$web)."
} else {
    Start-Process powershell -ArgumentList "-NoExit -Command `"Set-Location '$root\web'; `$env:RULER_API_PORT='$api'; npx vite --host 127.0.0.1 --port $web --strictPort`""
}
for ($i = 0; $i -lt 20 -and -not ((Test-Port $api) -and (Test-Port $web)); $i++) { Start-Sleep -Milliseconds 500 }
Start-Process "http://127.0.0.1:$web"
