@echo off
call "%~dp0JEV-Service.cmd" restart
exit /b %ERRORLEVEL%
