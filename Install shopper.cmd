@echo off
rem Double-click once. Installs shopper and puts its icon on the Desktop and in the Start menu.
rem Safe to run again: it keeps your settings, lists and sign-ins.
setlocal
cd /d "%~dp0"
title Installing shopper
if exist ".venv\Scripts\python.exe" goto libraries
set "PY="
where py >nul 2>nul && set "PY=py -3"
if not defined PY where python >nul 2>nul && set "PY=python"
if not defined PY goto nopython
%PY% -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 goto nopython
echo Preparing Python...
%PY% -m venv .venv
if errorlevel 1 goto failed
:libraries
echo Installing. The first time takes a few minutes...
".venv\Scripts\python.exe" -m pip install -q --disable-pip-version-check -e .
if errorlevel 1 goto failed
if not exist ".env" copy ".env.example" ".env" >nul
".venv\Scripts\python.exe" -m shopper.desktop install
if errorlevel 1 goto failed
if defined SHOPPER_NO_OPEN exit /b 0
echo Opening shopper...
".venv\Scripts\python.exe" -m shopper.desktop
if errorlevel 1 goto failed
echo Done. You can close this window.
timeout /t 5 >nul
exit /b 0
:nopython
echo Python 3.11 or newer is missing. Install it from https://www.python.org/downloads/
echo and tick "Add python.exe to PATH". Then double-click this file again.
if not defined SHOPPER_NO_OPEN pause
exit /b 1
:failed
echo.
echo Something went wrong. Take a screenshot of this window and send it to Claude.
if not defined SHOPPER_NO_OPEN pause
exit /b 1
