# Installs CodingAgent for this user, or updates it. No admin rights.
#
#   powershell -ExecutionPolicy ByPass -c "irm https://raw.githubusercontent.com/tann200/CodingAgent/main/install.ps1 | iex"
#
# It uses uv (https://docs.astral.sh/uv/), which also brings the right Python.
# With a file it installs that package:  $env:CODINGAGENT_PACKAGE = "codingagent-0.1.0-py3-none-any.whl"

function Install-CodingAgent {
    $ErrorActionPreference = 'Stop'
    $ProgressPreference = 'SilentlyContinue'  # the bar makes PowerShell 5 very slow
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    $repository = 'https://github.com/tann200/CodingAgent'

    # A program that runs cannot be replaced, and half an install is worse than an old one.
    $running = @(Get-Process -Name codingagent -ErrorAction SilentlyContinue)
    if ($running.Count -gt 0) { throw "CodingAgent is open. Close it, then run this again." }

    $folder = Join-Path ([IO.Path]::GetTempPath()) ("codingagent-" + [Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory -Path $folder | Out-Null
    try {
        $package = $env:CODINGAGENT_PACKAGE
        if (-not $package) {
            # Without a release this leads to the list of releases.
            $request = [Net.WebRequest]::Create("$repository/releases/latest")
            $request.Method = 'HEAD'
            $request.UserAgent = 'CodingAgent-install'
            $answer = $request.GetResponse()
            $latest = $answer.ResponseUri.AbsoluteUri
            $answer.Close()
            if ($latest -match '/releases/tag/v([0-9.]+)$') {
                $version = $Matches[1]
                $name = "codingagent-$version-py3-none-any.whl"
                Write-Host "Installing CodingAgent $version for this user."
                $package = Join-Path $folder $name
                $sums = Join-Path $folder 'sums'
                Invoke-WebRequest -UseBasicParsing "$repository/releases/download/v$version/$name" -OutFile $package
                Invoke-WebRequest -UseBasicParsing "$repository/releases/download/v$version/SHA256SUMS" -OutFile $sums
                $wanted = ''
                foreach ($line in Get-Content $sums) {
                    $parts = $line -split '\s+'
                    if ($parts.Count -ge 2 -and $parts[1].TrimStart('*') -eq $name) { $wanted = $parts[0] }
                }
                if (-not $wanted -or (Get-FileHash -Algorithm SHA256 $package).Hash -ne $wanted) {
                    throw 'The package is not the one that was published.'
                }
            } else {
                Write-Host 'There is no release yet: installing the current state of the main branch for this user.'
                $package = "$repository/archive/refs/heads/main.zip"
            }
        }

        $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
        if (-not (Get-Command uv -CommandType Application -ErrorAction SilentlyContinue)) {
            Write-Host 'uv is missing. Getting it from its makers, https://astral.sh/uv'
            $setup = Join-Path $folder 'uv.ps1'
            Invoke-WebRequest -UseBasicParsing 'https://astral.sh/uv/install.ps1' -OutFile $setup
            & powershell -NoProfile -ExecutionPolicy ByPass -File $setup
            if ($LASTEXITCODE -ne 0) { throw 'uv could not be installed.' }
        }

        # uv writes its progress to stderr; in PowerShell 5 that must not count as an error.
        $ErrorActionPreference = 'Continue'
        & uv tool install --force $package
        if ($LASTEXITCODE -ne 0) { throw 'uv says why above.' }
        $program = Join-Path (& uv tool dir --bin) 'codingagent.exe'
        & $program --version
        if ($LASTEXITCODE -ne 0) { throw 'It does not start.' }
        & uv tool update-shell *> $null
        $global:LASTEXITCODE = 0
        Write-Host ''
        Write-Host 'Done. Open a new terminal, go to your project, and type: codingagent'
        Write-Host 'Update: codingagent upgrade    Remove: uv tool uninstall codingagent'
    } finally {
        Remove-Item -Recurse -Force $folder -ErrorAction SilentlyContinue
    }
}

try {
    Install-CodingAgent
} catch {
    Write-Host "CodingAgent was not installed: $($_.Exception.Message)" -ForegroundColor Red
    # "exit" would close the window of somebody who pasted the line.
    if ($env:CI) { exit 1 }
}
