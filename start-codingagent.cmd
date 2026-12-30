@echo off
REM Starts CodingAgent on Windows: double-click this file, or run it in a terminal
REM from the folder of your project. The first start installs what is needed.

setlocal
set "HERE=%~dp0"

REM With options they are passed on, and the caller reads the result.
if not "%~1"=="" (
    call "%HERE%scripts\start_windows.bat" %*
    goto :end
)

REM A double-click starts in this folder: open the project of the last time, or a list to choose from.
if /i "%CD%\"=="%HERE%" (
    call "%HERE%scripts\start_windows.bat" --last-project
) else (
    call "%HERE%scripts\start_windows.bat"
)
if errorlevel 1 (
    echo.
    echo CodingAgent stopped with an error. The reason is above.
    if not defined CODINGAGENT_NO_PAUSE pause
    exit /b 1
)

:end
exit /b %ERRORLEVEL%
