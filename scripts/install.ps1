. "$PSScriptRoot\common.ps1"
$Fusion = Get-Item "$env:LOCALAPPDATA\Autodesk\webdeploy\production\*\Fusion360.exe" -ErrorAction SilentlyContinue
if ($Fusion) { Write-Host "Fusion" $Fusion.VersionInfo.ProductVersion } else { Write-Warning "Fusion not detected. Offline resources remain available." }
Push-Location $Root
try {
    & uv sync --locked --python 3.12 --no-dev --inexact
    if ($LASTEXITCODE -ne 0) { throw "Install uv and Python 3.12. Check dependency download." }
    Invoke-FusionMaintenance scripts/deploy.py install
    Invoke-FusionMaintenance scripts/clients.py templates
    & "$PSScriptRoot\doctor.ps1"
} finally { Pop-Location }
