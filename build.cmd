@echo off
setlocal
set "SCRIPT=%~dp0ps5\build_title.py"
if exist "%~dp0deps\windows\python\python.exe" goto bundled
where py >nul 2>nul
if not errorlevel 1 goto launcher
where python >nul 2>nul
if not errorlevel 1 goto python
>&2 echo build: Python 3 is required to run the build entry point.
exit /b 1

:bundled
"%~dp0deps\windows\python\python.exe" -I -B -u "%SCRIPT%" %*
exit /b %errorlevel%

:launcher
py -3 -I -B -u "%SCRIPT%" %*
exit /b %errorlevel%

:python
python -I -B -u "%SCRIPT%" %*
exit /b %errorlevel%
