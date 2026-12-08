$ErrorActionPreference = "Stop"

$repoRoot = $PSScriptRoot
$targetExecutable = [System.IO.Path]::GetFullPath(
    (Join-Path $repoRoot "dist\FootballBotDashboard.exe")
)
$runningExecutables = Get-CimInstance Win32_Process -Filter "Name='FootballBotDashboard.exe'" |
    Where-Object { $_.ExecutablePath -eq $targetExecutable }
if ($runningExecutables) {
    throw "Close the running FootballBotDashboard.exe window before rebuilding; Windows locks the active file."
}

$pythonLauncher = Get-Command "py" -ErrorAction SilentlyContinue
if (-not $pythonLauncher) {
    throw "Python 3.11 or newer is required. Install it from https://www.python.org/downloads/."
}

$pythonVersion = & $pythonLauncher.Source -3.11 -c "import sys; print('%d.%d' % sys.version_info[:2])"
if ($LASTEXITCODE -ne 0 -or [version]$pythonVersion -lt [version]"3.11") {
    throw "A working Python 3.11 installation is required to build the Windows executable."
}

$buildEnvironment = Join-Path $repoRoot ".build-venv"
$buildPython = Join-Path $buildEnvironment "Scripts\python.exe"
if (-not (Test-Path -LiteralPath $buildPython)) {
    & $pythonLauncher.Source -3.11 -m venv $buildEnvironment
    if ($LASTEXITCODE -ne 0) {
        throw "Could not create the isolated build environment."
    }
}

Write-Host "Installing the dashboard and executable build dependencies..."
& $buildPython -m pip install -r (Join-Path $repoRoot "requirements.txt") -r (Join-Path $repoRoot "requirements-build.txt")
if ($LASTEXITCODE -ne 0) {
    throw "Dependency installation failed."
}

Write-Host "Building a one-file Windows executable..."
& $buildPython -m PyInstaller `
    --noconfirm `
    --clean `
    --onefile `
    --console `
    --name FootballBotDashboard `
    --add-data "football_bot\dashboard.html;football_bot" `
    --collect-data certifi `
    (Join-Path $repoRoot "football_bot\desktop.py")
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed to build the dashboard executable."
}

Write-Host "Built: $(Join-Path $repoRoot 'dist\FootballBotDashboard.exe')"
