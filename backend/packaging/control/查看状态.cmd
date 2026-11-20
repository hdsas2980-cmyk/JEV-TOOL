@echo off
call "%~dp0JEV-Service.cmd" status
exit /b %ERRORLEVEL%
