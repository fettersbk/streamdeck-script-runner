$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$PluginRoot = Join-Path $RepoRoot "plugin"
$BundleDir = Join-Path $PluginRoot "com.scriptdeck.runner.sdPlugin"
$GuiReqs = Join-Path $RepoRoot "gui\requirements.txt"

Write-Host "=== Stream Deck Safe Script Runner - Setup ===" -ForegroundColor Cyan

if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    throw "Node.js 24+ is required. Install it from https://nodejs.org/ and re-run this script."
}
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    throw "Python 3.12+ is required. Install it from https://www.python.org/ and re-run this script."
}

Write-Host "[1/4] Installing Python GUI dependencies..."
python -m pip install --upgrade pip
python -m pip install -r $GuiReqs

Write-Host "[2/4] Installing Stream Deck plugin dependencies & building bundle..."
Push-Location $PluginRoot
try {
    if (Test-Path (Join-Path $PluginRoot "package-lock.json")) {
        npm ci
    } else {
        npm install
    }
    npm run build
    npm run validate
    npm run pack
}
finally {
    Pop-Location
}

Write-Host "[3/4] Linking plugin into Elgato Stream Deck..."
$StreamDeckDir = Join-Path $env:APPDATA "Elgato\StreamDeck\Plugins"
if (Test-Path $StreamDeckDir) {
    Push-Location $PluginRoot
    try {
        npx streamdeck link $BundleDir
        Write-Host "Linked into $StreamDeckDir." -ForegroundColor Green
    }
    finally {
        Pop-Location
    }
} else {
    Write-Host "Stream Deck plugin directory not found at $StreamDeckDir." -ForegroundColor Yellow
    Write-Host "Once Elgato Stream Deck 7.1+ is installed, double-click dist\com.scriptdeck.runner.streamDeckPlugin." -ForegroundColor Yellow
}

Write-Host "[4/4] Setup complete!" -ForegroundColor Green
Write-Host "Launch the GUI with: .\scripts\launch-gui.ps1"
