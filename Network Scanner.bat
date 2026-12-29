@echo off
title Network Scanner
pushd "%~dp0"
if exist "update-unfinished.txt" goto unfinished
:start
if not exist "python\python.exe" goto missing
if not exist "app\main.py" goto missing
rem One line, because an update can replace this file while the app runs, and Windows reads it line by line.
("python\python.exe" -I -B -X utf8 "app\main.py" %* || pause) & popd & exit /b

:unfinished
rem An update was cut off, as by a power loss. The files of the version before it are in a temporary folder.
set "WORK="
set /p WORK=<"update-unfinished.txt"
if not defined WORK goto lost
set "WORK=%TEMP%\%WORK%"
del "%WORK%\busy" >nul 2>&1
if exist "%WORK%\busy" goto busy
if not exist "%WORK%\old\app\main.py" goto lost
echo The last update was cut off. Putting back the version you had.
"%SystemRoot%\System32\robocopy.exe" "%WORK%\old\app" "app" /MIR /IS /IT /R:10 /W:1 >nul
if errorlevel 8 goto stuck
if not exist "%WORK%\old\python\python.exe" goto beside
"%SystemRoot%\System32\robocopy.exe" "%WORK%\old\python" "python" /MIR /IS /IT /R:10 /W:1 >nul
if errorlevel 8 goto stuck
:beside
for %%F in (README.md CHANGELOG.md) do if exist "%WORK%\old\%%F" copy /y "%WORK%\old\%%F" "%%F" >nul
echo Done. Your data was not changed.
rem One line again, because it replaces this file. The last part starts the launcher that was put back.
copy /y "%WORK%\old\Network Scanner.bat" "Network Scanner.bat" >nul & del "update-unfinished.txt" & echo done>"%WORK%\done" & "%~f0" %*

:lost
del "update-unfinished.txt"
echo The last update was cut off, and the files of the version you had are gone.
echo If Network Scanner does not start now, extract the newest zip into this folder.
echo Your data was not changed.
echo.
pause
goto start

:busy
echo An update is being installed in another window. Wait until it is finished.
echo.
pause
popd
exit /b 1

:stuck
echo The version you had could not be put back, because a file is in use.
echo Close other programs that use this folder, then start Network Scanner again.
echo.
pause
popd
exit /b 1

:missing
echo Network Scanner is not complete in this folder.
echo.
echo If you opened this from inside a zip file, extract the whole zip first,
echo then open Network Scanner.bat from the extracted folder.
echo.
pause
popd
exit /b 1
