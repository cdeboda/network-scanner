@echo off
title Network Scanner
pushd "%~dp0"
if not exist "python\python.exe" goto missing
if not exist "app\main.py" goto missing
"python\python.exe" -I -B -X utf8 "app\main.py" %*
if errorlevel 1 pause
popd
exit /b

:missing
echo Network Scanner is not complete in this folder.
echo.
echo If you opened this from inside a zip file, extract the whole zip first,
echo then open Network Scanner.bat from the extracted folder.
echo.
pause
popd
exit /b 1
