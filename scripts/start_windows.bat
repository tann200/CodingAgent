@echo off
REM CodingAgent Windows CMD startup wrapper.
REM Delegates cleanly to start_windows.ps1 using pwsh or Windows PowerShell
REM with UTF-8 codepage and ExecutionPolicy Bypass for this process only.

setlocal
chcp 65001 >nul 2>&1

set "PS_SCRIPT=%~dp0start_windows.ps1"
set "PS_HOST="
where powershell >nul 2>&1 && set "PS_HOST=powershell"
where pwsh >nul 2>&1 && set "PS_HOST=pwsh"

if not defined PS_HOST (
    echo [codingagent] error: PowerShell ^(pwsh or powershell.exe^) was not found on PATH. 1>&2
    exit /b 1
)

REM Not inside a block: there CMD would read the exit code before the program ran.
%PS_HOST% -NoProfile -ExecutionPolicy Bypass -File "%PS_SCRIPT%" %*
exit /b %ERRORLEVEL%
