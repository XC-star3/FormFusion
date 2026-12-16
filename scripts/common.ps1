$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
$Python = Join-Path $Root ".venv\Scripts\python.exe"
function Invoke-FusionMaintenance {
    param([Parameter(ValueFromRemainingArguments=$true)][string[]]$Parameters)
    & $Python -X utf8 @Parameters
    if ($LASTEXITCODE -ne 0) { throw "Fusion maintenance failed ($LASTEXITCODE)" }
}
