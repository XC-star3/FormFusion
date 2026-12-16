. "$PSScriptRoot\common.ps1"
Invoke-FusionMaintenance "$PSScriptRoot\clients.py" remove
Invoke-FusionMaintenance "$PSScriptRoot\deploy.py" remove
Write-Host "Removed managed integrations, add-in and Skill. Local source, runtime, backups and snapshots retained. Restart Fusion to unload the running add-in."
