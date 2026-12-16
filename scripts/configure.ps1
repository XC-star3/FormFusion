param([Parameter(Mandatory=$true)][ValidateSet("ClaudeCode","ClaudeDesktop","Gemini","Codex","Cursor","VSCode","OpenCode","CherryStudio","Generic","Cline","RooCode")][string[]]$Client)
. "$PSScriptRoot\common.ps1"
Invoke-FusionMaintenance "$PSScriptRoot\clients.py" configure ($Client -join ",")
