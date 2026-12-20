@echo off
setlocal
call "%~dp0Sync-StarStrings.cmd" uninstall %*
exit /b %ERRORLEVEL%
