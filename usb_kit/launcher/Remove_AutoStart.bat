@echo off
rem Removes the "start TERRA-CORE when this pendrive is plugged in" setting from this PC.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0autostart_remove.ps1"
pause
