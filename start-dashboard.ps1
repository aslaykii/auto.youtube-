$ErrorActionPreference = "Stop"

$repoRoot = $PSScriptRoot
$venvPython = Join-Path $repoRoot ".venv\Scripts\python.exe"
$serverProcess = $null

try {
    Remove-Item Env:\GOOGLE_CLIENT_ID -ErrorAction SilentlyContinue
    Remove-Item Env:\GOOGLE_CLIENT_SECRET -ErrorAction SilentlyContinue

    $pythonLauncher = Get-Command "py" -ErrorAction SilentlyContinue
    if ($pythonLauncher) {
        $pythonCommand = $pythonLauncher.Source
        $pythonPrefix = @("-3")
    } else {
        $pythonLauncher = Get-Command "python" -ErrorAction SilentlyContinue
        if (-not $pythonLauncher) {
            throw "Python 3.11 or newer is required. Install it from https://www.python.org/downloads/ and rerun this script."
        }
        $pythonCommand = $pythonLauncher.Source
        $pythonPrefix = @()
    }

    $versionOutput = & $pythonCommand @pythonPrefix -c "import sys; print('%d.%d' % sys.version_info[:2])"
    if ($LASTEXITCODE -ne 0) {
        throw "Could not start Python. Install Python 3.11 or newer and rerun this script."
    }
    if ([version]$versionOutput -lt [version]"3.11") {
        throw "Python 3.11 or newer is required; found Python $versionOutput."
    }

    if (-not (Test-Path -LiteralPath $venvPython)) {
        Write-Host "Creating the project virtual environment..."
        & $pythonCommand @pythonPrefix -m venv (Join-Path $repoRoot ".venv")
        if ($LASTEXITCODE -ne 0) {
            throw "Could not create .venv."
        }
    }

    if (-not (Test-Path -LiteralPath $venvPython)) {
        throw "The existing .venv does not contain a Windows Python interpreter. Remove .venv and rerun this script."
    }

    $venvVersionOutput = & $venvPython -c "import sys; print('%d.%d' % sys.version_info[:2])"
    if ($LASTEXITCODE -ne 0 -or [version]$venvVersionOutput -lt [version]"3.11") {
        throw "The existing .venv uses an unsupported Python version. Remove .venv and rerun this script with Python 3.11 or newer installed."
    }

    Write-Host "Installing the project requirements..."
    & $venvPython -m pip install -r (Join-Path $repoRoot "requirements.txt")
    if ($LASTEXITCODE -ne 0) {
        throw "Dependency installation failed."
    }

    $startInfo = New-Object System.Diagnostics.ProcessStartInfo
    $startInfo.FileName = $venvPython
    $startInfo.WorkingDirectory = $repoRoot
    $startInfo.Arguments = "-m football_bot.oauth_server"
    $startInfo.UseShellExecute = $false
    foreach ($name in @(
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "RENDER",
        "RENDER_EXTERNAL_URL",
        "PUBLIC_BASE_URL",
        "OAUTH_REDIRECT_URI",
        "PORT"
    )) {
        $startInfo.EnvironmentVariables.Remove($name)
    }
    $serverProcess = [System.Diagnostics.Process]::Start($startInfo)

    $dashboardUrl = "http://localhost:8765"
    $deadline = (Get-Date).AddSeconds(30)
    $ready = $false
    while ((Get-Date) -lt $deadline) {
        if ($serverProcess.HasExited) {
            throw "The dashboard server stopped before it became ready."
        }
        try {
            $health = Invoke-WebRequest -Uri "$dashboardUrl/healthz" -TimeoutSec 2 -UseBasicParsing
            if ($health.StatusCode -eq 200) {
                $ready = $true
                break
            }
        } catch {
            Start-Sleep -Milliseconds 500
        }
    }
    if (-not $ready) {
        throw "The dashboard did not become ready within 30 seconds."
    }

    Write-Host "Dashboard is ready. Set up Google and connect YouTube in the page."
    Write-Host "Keep this window open; press Ctrl+C to stop the dashboard."
    Start-Process $dashboardUrl
    $serverProcess.WaitForExit()
    if ($serverProcess.ExitCode -ne 0) {
        throw "The dashboard server exited with an error."
    }
} finally {
    Remove-Item Env:\GOOGLE_CLIENT_ID -ErrorAction SilentlyContinue
    Remove-Item Env:\GOOGLE_CLIENT_SECRET -ErrorAction SilentlyContinue

    if ($serverProcess -and -not $serverProcess.HasExited) {
        Stop-Process -Id $serverProcess.Id -ErrorAction SilentlyContinue
        $serverProcess.WaitForExit()
    }
}
