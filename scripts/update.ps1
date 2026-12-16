. "$PSScriptRoot\common.ps1"
& "$PSScriptRoot\install.ps1"
Invoke-FusionMaintenance "$PSScriptRoot\clients.py" update
Write-Host "Reload FusionDesignBridge in Fusion after updates."
