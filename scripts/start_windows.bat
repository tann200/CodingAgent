@echo off
REM CodingAgent Windows CMD / double-click startup wrapper.
REM Delegates cleanly to start_windows.ps1 using pwsh or Windows PowerShell
REM with UTF-8 codepage and ExecutionPolicy Bypass for this process only.

setlocal
chcp 65001 >nul 2>&1

set "SCRIPT_DIR=%~dp0"
set "PS_SCRIPT=%SCRIPT_DIR%start_windows.ps1"

where pwsh >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    pwsh -NoProfile -ExecutionPolicy Bypass -File "%PS_SCRIPT%" %*
    exit /b %ERRORLEVEL%
)

where powershell >nul 2>&1
if %ERRORLEVEL% EQU 0 (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%PS_SCRIPT%" %*
    exit /b %ERRORLEVEL%
)

echo [codingagent] error: PowerShell (pwsh or powershell.exe) was not found on PATH. 1>&2
exit /b 1
