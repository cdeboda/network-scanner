@echo off
title Network Scanner setup
rem Only needed after downloading the source from GitHub: gets the python folder. The full zip already has it.
if not exist "%~dp0tools\setup-windows.ps1" goto missing
set "PSModulePath="
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\setup-windows.ps1"
set "result=%errorlevel%"
echo.
pause
exit /b %result%

:missing
echo Setup is not complete in this folder.
echo If you opened this from inside a zip file, extract the whole zip first,
echo then open Setup.bat from the extracted folder.
echo.
pause
exit /b 1
