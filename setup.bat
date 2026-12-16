@echo off
rem ClipCut one-time setup for Windows. Double-click this file.
title ClipCut setup
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0windows\setup.ps1"
echo.
pause
