# Start the map editor on this PC (local only): engine server + web page, then open the browser.
#   .\start-editor.ps1             -> the folder used last; the Folder button in the editor opens any other (D-84)
#   .\start-editor.ps1 -Synthetic  -> a generated fake kitchen (safe for screenshots)
#   .\start-editor.ps1 -Review     -> T-111: the owner's map review (data\review-batch-1, made on first use) at /?review=1
#                                    (start-review.cmd does this on a double-click)
# Already running? Then it only opens the browser (clicking twice is harmless).
# Best started by double-clicking start-editor.cmd in Explorer: then the two server windows
# don't depend on the Claude app (if the app closes or updates, servers started from its terminal close with it).
# Close the two server windows to stop.
param([switch]$Synthetic, [switch]$Review)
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
if ($Review) {
    # T-111: the review set reads the owner's own-kitchen photos and the engine's drafts of them in place (nothing is
    # written there; D-164 / D-269: own photos only); answers and fixes go to data\review-batch-1\edits. Made once;
    # later starts reuse it (the answers stay).
    $set = Join-Path $root 'data\review-batch-1'
    if (-not (Test-Path (Join-Path $set 'set.json'))) {
        & "$root\server\.venv\Scripts\python.exe" "$root\server\scripts\make_review_set.py" --out $set
        if ($LASTEXITCODE -ne 0) { Write-Host 'The review set could not be made (see the line above).'; exit 1 }
    }
    for ($i = 0; $i -lt 40 -and -not (Test-Port $api); $i++) { Start-Sleep -Milliseconds 500 }
    try {
        $body = @{ path = $set } | ConvertTo-Json
        Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:$api/api/v1/set" -ContentType 'application/json; charset=utf-8' -Body $body | Out-Null
    } catch {
        Write-Host "The editor server did not open the review folder: $($_.Exception.Message)"
        exit 1
    }
    $n = (Get-Content (Join-Path $set 'set.json') -Raw -Encoding UTF8 | ConvertFrom-Json).kitchens.Count
    Write-Host "Review open: $n maps, http://127.0.0.1:$web/?review=1 (this PC only)."
    Write-Host 'Away from the PC: Chrome Remote Desktop (remotedesktop.google.com/access) shows this screen; double-click start-review.cmd there.'
    Start-Process "http://127.0.0.1:$web/?review=1"
} else {
    Start-Process "http://127.0.0.1:$web"
}
