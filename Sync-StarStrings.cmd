@echo off
setlocal
pushd "%~dp0"

if exist "%~dp0runtime\python.exe" (
    "%~dp0runtime\python.exe" -m starstrings_sync --from-cmd-launcher %*
) else (
    set "PYTHONPATH=%~dp0"
    python.exe -m starstrings_sync --from-cmd-launcher %*
)
set "EXIT_CODE=%ERRORLEVEL%"

popd
exit /b %EXIT_CODE%
