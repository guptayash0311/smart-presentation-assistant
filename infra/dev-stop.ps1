# Stop all backend services locally on Windows
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$ROOT = (Resolve-Path "$ScriptDir\..").Path
$RunDir = Join-Path $ROOT ".run"

if (Test-Path $RunDir) {
    Get-ChildItem -Path $RunDir -Filter "*.pid" | ForEach-Object {
        $rawPid = (Get-Content $_.FullName).Trim()
        if ($rawPid -match '^\d+$') {
            $pidInt = [int]$rawPid
            $name = $_.BaseName
            Write-Host "Stopping $name ($pidInt)"
            Stop-Process -Id $pidInt -Force -ErrorAction SilentlyContinue
        }
        Remove-Item $_.FullName -Force -ErrorAction SilentlyContinue
    }
}
Write-Host "Done."
