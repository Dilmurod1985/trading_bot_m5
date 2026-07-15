# Restart the trading bot cleanly, then keep it running with auto-restart.
# Used by the Windows Task Scheduler task. Runs from the deployment folder.

$BotDir = Resolve-Path (Join-Path $PSScriptRoot "..")
$VenvPython = Join-Path $BotDir ".venv\Scripts\python.exe"
if (-not (Test-Path $VenvPython)) { $VenvPython = "python" }
$MainScript = Join-Path $BotDir "main.py"
$LogDir = Join-Path $BotDir "logs"
if (-not (Test-Path $LogDir)) { New-Item -ItemType Directory -Path $LogDir | Out-Null }

$MaxRestarts = 1000
$RestartDelaySec = 10

Write-Output "[$(Get-Date)] Bot supervisor started (max restarts=$MaxRestarts)"

for ($i = 1; $i -le $MaxRestarts; $i++) {
    Write-Output "[$(Get-Date)] Launch #$i"
    & $VenvPython $MainScript
    $code = $LASTEXITCODE
    Write-Output "[$(Get-Date)] Bot exited with code $code; restarting in ${RestartDelaySec}s"
    Start-Sleep -Seconds $RestartDelaySec
}
