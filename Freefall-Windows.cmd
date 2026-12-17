@echo off
setlocal
set "PYTHONPATH=%~dp0src;%~dp0build\windows-patched\python"
set "PYTHONIOENCODING=utf-8"
set "BRAIN_PY=%~dp0build\windows-patched\python-runtime"
if not exist "%BRAIN_PY%\pythonw.exe" set "BRAIN_PY=%ProgramFiles%\Freefall\brain\python"
if not exist "%BRAIN_PY%\pythonw.exe" (
    echo Prepare the patched Windows runtime with scripts\build-windows-patched.ps1.
    pause
    exit /b 2
)
if "%~1"=="" goto desktop
"%BRAIN_PY%\python.exe" -X utf8 -B -m freefall.windows_launcher %*
exit /b %ERRORLEVEL%
:desktop
start "" "%BRAIN_PY%\pythonw.exe" -X utf8 -B -m freefall.windows_launcher
