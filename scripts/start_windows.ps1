<#
.SYNOPSIS
    CodingAgent Windows startup script (PowerShell 5.1+ / PowerShell 7+).

.DESCRIPTION
    Bootstraps a Python 3.11+ virtual environment in <repo>\.venv (using `uv`
    if installed, otherwise standard `venv` + `pip`), keeps dependencies synced
    with pyproject.toml, configures UTF-8 console encoding for Textual, and
    launches CodingAgent from the caller's current working directory.

.EXAMPLE
    .\scripts\start_windows.ps1
    .\scripts\start_windows.ps1 --task "Inspect repository"
    .\scripts\start_windows.ps1 doctor
    $env:CODINGAGENT_REINSTALL = "1"; .\scripts\start_windows.ps1
    $env:CODINGAGENT_BOOTSTRAP_ONLY = "1"; .\scripts\start_windows.ps1
#>

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$RepoRoot = (Resolve-Path (Join-Path $ScriptDir "..")).Path
$VenvDir = Join-Path $RepoRoot ".venv"
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$VenvExe = Join-Path $VenvDir "Scripts\codingagent.exe"
$StampFile = Join-Path $VenvDir ".codingagent_deps_stamp"
$PyProject = Join-Path $RepoRoot "pyproject.toml"

# Ensure UTF-8 encoding so Textual UI and file operations avoid cp1252 crashes.
try {
    [Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
} catch {
    # Non-interactive / redirected stdio host — safe to continue.
}
$env:PYTHONUTF8 = if ($env:PYTHONUTF8) { $env:PYTHONUTF8 } else { "1" }
$env:PYTHONIOENCODING = if ($env:PYTHONIOENCODING) { $env:PYTHONIOENCODING } else { "utf-8" }

function Test-Python311 {
    param(
        [Parameter(Mandatory = $true)][string]$Exe,
        [string[]]$PrefixArgs = @()
    )
    try {
        $cmd = Get-Command $Exe -ErrorAction SilentlyContinue
        if (-not $cmd) { return $false }
        # Skip the Microsoft Store alias stub which opens Store / exits 9009.
        if ($cmd.Source -like "*\WindowsApps\python*.exe") { return $false }
        $allArgs = @($PrefixArgs) + @("-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)")
        & $cmd.Source @allArgs *> $null
        return ($LASTEXITCODE -eq 0)
    } catch {
        return $false
    }
}

function Find-Python311 {
    if ($env:CODINGAGENT_PYTHON) {
        if (Test-Python311 -Exe $env:CODINGAGENT_PYTHON) {
            return @{ Exe = $env:CODINGAGENT_PYTHON; PrefixArgs = @() }
        }
        Write-Error "[codingagent] CODINGAGENT_PYTHON='$($env:CODINGAGENT_PYTHON)' is not a valid Python 3.11+ interpreter."
        exit 1
    }

    foreach ($ver in @("-3.13", "-3.12", "-3.11", "-3")) {
        if (Test-Python311 -Exe "py" -PrefixArgs @($ver)) {
            return @{ Exe = "py"; PrefixArgs = @($ver) }
        }
    }
    foreach ($candidate in @("python3.13", "python3.12", "python3.11", "python3", "python")) {
        if (Test-Python311 -Exe $candidate) {
            return @{ Exe = (Get-Command $candidate).Source; PrefixArgs = @() }
        }
    }
    return $null
}

function Get-PyProjectHash {
    if (-not (Test-Path $PyProject)) { return "" }
    return (Get-FileHash -Path $PyProject -Algorithm SHA256).Hash.ToLowerInvariant()
}

$HasUv = $null -ne (Get-Command "uv" -ErrorAction SilentlyContinue)
$NeedInstall = $false

if (-not (Test-Path $VenvPython)) {
    $Py = Find-Python311
    if ($null -eq $Py -and -not $HasUv) {
        [Console]::Error.WriteLine("[codingagent] error: Python 3.11 or newer is required on Windows.")
        [Console]::Error.WriteLine("Install via winget or python.org:")
        [Console]::Error.WriteLine("  winget install Python.Python.3.12")
        [Console]::Error.WriteLine("Then open a new terminal and re-run .\scripts\start_windows.ps1")
        exit 1
    }

    [Console]::Error.WriteLine("[codingagent] Creating virtual environment at $VenvDir ...")
    if ($HasUv) {
        # Without a Python on this computer, uv brings one.
        $wanted = "3.12"
        if ($null -ne $Py) {
            $wanted = (& $Py.Exe @($Py.PrefixArgs + @("-c", "import sys; print(sys.executable)"))).Trim()
        }
        & uv venv --python $wanted $VenvDir
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } else {
        & $Py.Exe @($Py.PrefixArgs + @("-m", "venv", $VenvDir))
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    $NeedInstall = $true
}

$TargetHash = Get-PyProjectHash
$CurrentHash = if (Test-Path $StampFile) { (Get-Content $StampFile -Raw).Trim() } else { "" }

if ($env:CODINGAGENT_REINSTALL -eq "1" -or $NeedInstall -or (-not (Test-Path $VenvExe)) -or ($TargetHash -ne $CurrentHash)) {
    [Console]::Error.WriteLine("[codingagent] Installing CodingAgent dependencies from pyproject.toml ...")
    if ($HasUv) {
        & uv pip install --python $VenvPython -e $RepoRoot
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } else {
        # Windows PowerShell 5.1 makes an error of every line that a program writes to stderr while it is redirected.
        $ErrorActionPreference = "Continue"
        & $VenvPython -m pip install --upgrade pip *> $null
        $ErrorActionPreference = "Stop"
        & $VenvPython -m pip install -e $RepoRoot
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
    if ($TargetHash) {
        Set-Content -Path $StampFile -Value $TargetHash -NoNewline
    }
}

if ($env:CODINGAGENT_BOOTSTRAP_ONLY -eq "1") {
    Write-Output "[codingagent] Bootstrap complete: $VenvExe"
    exit 0
}

# Preserve caller working directory and forward all CLI arguments verbatim.
if (Test-Path $VenvExe) {
    & $VenvExe @args
    exit $LASTEXITCODE
}

$env:PYTHONPATH = if ($env:PYTHONPATH) { "$RepoRoot;$($env:PYTHONPATH)" } else { $RepoRoot }
& $VenvPython -m src.main @args
exit $LASTEXITCODE
