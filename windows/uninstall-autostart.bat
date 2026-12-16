@echo off
rem Stops ClipCut from starting at login. (Close the "ClipCut bot" window to stop the running bot.)
del "%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\ClipCut bot.lnk" 2>nul
echo ClipCut will no longer start at login.
pause
