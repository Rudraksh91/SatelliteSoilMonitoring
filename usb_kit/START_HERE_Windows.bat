@echo off
rem TERRA-CORE AgriSat pendrive launcher for Windows. Double-click this file.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0launcher\windows.ps1"
if errorlevel 1 pause
