$ErrorActionPreference = "Stop"

$repoRoot = $PSScriptRoot
$venvPython = Join-Path $repoRoot ".venv\Scripts\python.exe"
$serverProcess = $null
$clientId = $null
$clientSecret = $null
$secureSecret = $null
$secretPointer = [IntPtr]::Zero

try {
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
    $pythonVersion = [version]$versionOutput
    if ($pythonVersion -lt [version]"3.11") {
        throw "Python 3.11 or newer is required; found Python $pythonVersion."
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

    Write-Host "Google Cloud OAuth Web Client required redirect URI:"
    Write-Host "http://localhost:8765/oauth/callback"

    $clientId = $env:GOOGLE_CLIENT_ID
    if ([string]::IsNullOrWhiteSpace($clientId)) {
        $clientId = Read-Host "Google OAuth Client ID"
    }
    if ([string]::IsNullOrWhiteSpace($clientId)) {
        throw "A Google OAuth Client ID is required."
    }

    $clientSecret = $env:GOOGLE_CLIENT_SECRET
    if ([string]::IsNullOrEmpty($clientSecret)) {
        $secureSecret = Read-Host "Google OAuth Client Secret" -AsSecureString
        if ($secureSecret.Length -eq 0) {
            throw "A Google OAuth Client Secret is required."
        }
        $secretPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secureSecret)
        $clientSecret = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($secretPointer)
    }

    $env:GOOGLE_CLIENT_ID = $clientId
    $env:GOOGLE_CLIENT_SECRET = $clientSecret

    $startInfo = New-Object System.Diagnostics.ProcessStartInfo
    $startInfo.FileName = $venvPython
    $startInfo.WorkingDirectory = $repoRoot
    $startInfo.Arguments = "-m football_bot.oauth_server"
    $startInfo.UseShellExecute = $false
    $serverProcess = [System.Diagnostics.Process]::Start($startInfo)

    $dashboardUrl = "http://localhost:8765"
    $healthUrl = "$dashboardUrl/healthz"
    $deadline = (Get-Date).AddSeconds(30)
    $ready = $false
    while ((Get-Date) -lt $deadline) {
        if ($serverProcess.HasExited) {
            throw "The dashboard server stopped before it became ready."
        }
        try {
            $health = Invoke-WebRequest -Uri $healthUrl -TimeoutSec 2 -UseBasicParsing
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

    Write-Host "Dashboard is ready. Keep this window open; press Ctrl+C to stop it."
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
    if ($secretPointer -ne [IntPtr]::Zero) {
        [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($secretPointer)
    }
    if ($secureSecret) {
        $secureSecret.Dispose()
    }
    $clientId = $null
    $clientSecret = $null
    $secureSecret = $null
}
