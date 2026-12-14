$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$PluginRoot = Join-Path $RepoRoot "plugin"
$StandaloneBundle = Join-Path $PluginRoot "dist\standalone.js"
$GuiEntry = Join-Path $RepoRoot "gui\main.py"

if (-not (Test-Path $StandaloneBundle)) {
    Write-Host "Plugin standalone engine not built yet. Running initial setup..." -ForegroundColor Yellow
    & (Join-Path $PSScriptRoot "setup-friend.ps1")
}

python $GuiEntry
