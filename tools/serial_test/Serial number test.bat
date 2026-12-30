@echo off
title Serial number test
pushd "%~dp0"
if not exist "python\python.exe" goto missing
if not exist "test\serial_test.py" goto missing
"python\python.exe" -I -B -X utf8 "test\serial_test.py"
echo.
pause
popd
exit /b

:missing
echo Extract the whole zip first, then open this file from the extracted folder.
echo.
pause
popd
exit /b 1
