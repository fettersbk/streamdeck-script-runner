param(
    [string]$ButtonName = "Stream Deck"
)

$timestamp = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
Write-Output "[$timestamp] Hello from ScriptDeck! Triggered by: $ButtonName"
Write-Output "Computer: $env:COMPUTERNAME | User: $env:USERNAME"
