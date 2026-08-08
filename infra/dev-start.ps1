# Start all backend services locally on Windows (requires Mongo + Redis already running).
$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ROOT = (Resolve-Path "$ScriptDir\..").Path

Set-Location $ROOT

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "Created .env from .env.example"
}

# Set PYTHONPATH
$env:PYTHONPATH = "$ROOT"

# Load .env into process environment
Get-Content ".env" | Where-Object { $_ -and -not $_.StartsWith("#") } | ForEach-Object {
    $parts = $_ -split '=', 2
    if ($parts.Count -eq 2) {
        [System.Environment]::SetEnvironmentVariable($parts[0].Trim(), $parts[1].Trim(), "Process")
    }
}

$RunDir = Join-Path $ROOT ".run"
if (-not (Test-Path $RunDir)) {
    New-Item -ItemType Directory -Path $RunDir | Out-Null
}

function Start-ServiceProcess {
    param (
        [string]$Name,
        [string]$SubDir,
        [int]$Port
    )
    Write-Host "Starting $Name on :$Port"
    $TargetDir = Join-Path $ROOT $SubDir
    $LogFile = Join-Path $RunDir "$Name.log"
    $ErrFile = Join-Path $RunDir "$Name.err.log"
    $PidFile = Join-Path $RunDir "$Name.pid"

    $env:PORT = "$Port"
    $proc = Start-Process -FilePath "python" -ArgumentList "app.py" -WorkingDirectory $TargetDir -RedirectStandardOutput $LogFile -RedirectStandardError $ErrFile -PassThru -NoNewWindow
    $proc.Id | Out-File -FilePath $PidFile -Encoding ascii
}

Start-ServiceProcess "ingest-gateway" "services/ingest-gateway" 8001
Start-ServiceProcess "asr" "services/asr-service" 8002
Start-ServiceProcess "deck-ingest" "services/deck-ingest-service" 8003
Start-ServiceProcess "analysis" "services/analysis-service" 8004
Start-ServiceProcess "report" "services/report-service" 8005

Write-Host "Services started. Logs in .run\*.log and .run\*.err.log  PIDs in .run\*.pid"
Write-Host "Health: Invoke-RestMethod http://localhost:8001/health"
