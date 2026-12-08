@echo off
rem Exports the school horror game (games\school) as a web build into data\game_build\
rem so phones can run it themselves: start.bat (Games planet) or launchers\phone_games_test.bat, then https://<laptop-ip>:8443/game/
cd /d "%~dp0.."
set GODOT=E:\Godot\Godot_v4.7-stable_win64.exe\Godot_v4.7-stable_win64.exe
if not exist "%GODOT%" (
  echo Godot 4.7 was not found at %GODOT%
  echo Edit the GODOT line at the top of this file.
  pause
  exit /b 1
)
if not exist data\game_build mkdir data\game_build
"%GODOT%" --headless --path games\school --export-release "Web" ..\..\data\game_build\index.html
copy /y phone_games\game_web\hmd_web.js data\game_build\hmd_web.js >nul
echo Built data\game_build\  (open https://<laptop-ip>:8443/game/ on the phone)
