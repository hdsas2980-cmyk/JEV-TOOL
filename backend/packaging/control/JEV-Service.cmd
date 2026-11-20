@echo off
setlocal
chcp 65001 >nul 2>nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0JEV-Service.ps1" %*
set "JEV_EXIT=%ERRORLEVEL%"
if not "%~1"=="" pause
if not "%JEV_EXIT%"=="0" if "%~1"=="" pause
exit /b %JEV_EXIT%
