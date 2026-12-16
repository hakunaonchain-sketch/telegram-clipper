@echo off
rem Runs the ClipCut Telegram bot and restarts it if it ever stops. Close this window to stop the bot.
title ClipCut bot (leave this window open)
cd /d "%~dp0"
set PYTHONUTF8=1
set PYTHONUNBUFFERED=1
if exist "%~dp0tools\ffmpeg\bin\ffmpeg.exe" set "PATH=%~dp0tools\ffmpeg\bin;%PATH%"
if exist "%~dp0tools\deno\deno.exe" set "PATH=%~dp0tools\deno;%PATH%"
if not exist ".venv\Scripts\python.exe" (
  echo ClipCut is not set up yet. Double-click setup.bat first.
  pause
  exit /b 1
)
:loop
echo [%date% %time%] ClipCut starting
".venv\Scripts\python.exe" -m clipper.bot serve
if "%errorlevel%"=="3" (
  echo ClipCut is already running in another window. This window will close.
  timeout /t 8 >nul
  exit /b 0
)
echo [%date% %time%] ClipCut stopped (code %errorlevel%). Restarting in 15 seconds. Close this window to stop it.
timeout /t 15 /nobreak >nul
goto loop
