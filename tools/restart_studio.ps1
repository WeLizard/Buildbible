# Restart the owner's Studio so that Python changes take effect (web/ changes need only a page reload).
# An agent runs it itself after its Python change, without asking the owner (owner 12.12.2026, AGENTS.md "Проверки").
# It refuses while the Studio works: a job with a live worker (tools/studio_busy.py) or a child process
# (an agent run, a job's tool). Programs opened from the Studio are its children too, but they go on without it and
# do not hold it. -Force restarts anyway: only on the owner's word.
#   pwsh -NoProfile -File tools/restart_studio.ps1 [-Port 8790] [-WaitSeconds 90] [-Force]
# The Studio is brought back by whatever keeps it running on this computer (a scheduled task);
# the script stops the listening uvicorn of BuildBible and waits for a new process on the same port.
param(
    [int]$Port = 8790,
    [int]$WaitSeconds = 90,
    [switch]$Force
)
$ErrorActionPreference = 'Stop'

$conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $conn) { throw "Nothing listens on port $Port" }
$studio = Get-CimInstance Win32_Process -Filter "ProcessId=$($conn.OwningProcess)"
if ($studio.CommandLine -notmatch 'uvicorn' -or $studio.CommandLine -notmatch 'buildbible\.server\.app') {
    throw "Port $Port is not the BuildBible Studio: $($studio.CommandLine)"
}
$parent = Get-CimInstance Win32_Process -Filter "ProcessId=$($studio.ParentProcessId)" -ErrorAction SilentlyContinue

if (-not $Force) {
    $python = ($studio.CommandLine -replace '^"([^"]+)".*$', '$1')
    if (-not (Test-Path $python)) { $python = 'python' }
    $check = Join-Path $PSScriptRoot 'studio_busy.py'
    $opened = @(& $python -B $check --services)
    $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($studio.ProcessId)" -ErrorAction SilentlyContinue | Where-Object { "$($_.ProcessId)" -notin $opened })
    if ($children.Count) {
        throw "The Studio is working, not restarted: child processes $(($children | ForEach-Object { "$($_.ProcessId) $($_.Name)" }) -join ', ')"
    }
    $busy = & $python -B $check 2>&1
    if ($LASTEXITCODE -ne 0) { throw "The Studio is working, not restarted:`n$($busy -join "`n")" }
}

Stop-Process -Id $studio.ProcessId -Force
if ($parent -and $parent.CommandLine -match 'uvicorn') {  # the reloader parent would start the old child again
    Stop-Process -Id $parent.ProcessId -Force -ErrorAction SilentlyContinue
}

$deadline = (Get-Date).AddSeconds($WaitSeconds)
while ((Get-Date) -lt $deadline) {
    Start-Sleep -Seconds 2
    $next = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($next -and $next.OwningProcess -ne $studio.ProcessId) {
        "Studio is back on port ${Port}: process $($next.OwningProcess)"
        exit 0
    }
}
throw "The Studio did not come back on port $Port in $WaitSeconds s"
