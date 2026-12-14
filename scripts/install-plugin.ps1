$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$PluginRoot = Join-Path $RepoRoot "plugin"
$BundleDir = Join-Path $PluginRoot "com.scriptdeck.runner.sdPlugin"

Write-Host "Building ScriptDeck Runner Stream Deck SDK plugin..."
Push-Location $PluginRoot
try {
    npm run build
    npm run validate
    npx streamdeck link $BundleDir
    Write-Host "Plugin linked to Elgato Stream Deck. Restart the Stream Deck application if it is currently running."
}
finally {
    Pop-Location
}
