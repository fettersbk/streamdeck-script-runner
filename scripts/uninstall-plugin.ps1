$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$PluginRoot = Join-Path $RepoRoot "plugin"

Push-Location $PluginRoot
try {
    npx streamdeck unlink com.scriptdeck.runner
    Write-Host "Unlinked com.scriptdeck.runner from Elgato Stream Deck."
}
finally {
    Pop-Location
}
