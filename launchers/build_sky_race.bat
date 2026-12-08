@echo off
rem Builds Sky Race (games\sky_race) twice:
rem   data\sky_race_web\  the web build the phone runs itself      (Games planet: "Sky Race")
rem   data\sky_race_exe\  SkyRace.exe, runs on this laptop and MVR streams it to the headset
rem                        (Games planet / desktop app Library: "Sky Race (laptop)")
cd /d "%~dp0.."
set GODOT=E:\Godot\Godot_v4.7-stable_win64.exe\Godot_v4.7-stable_win64.exe
if not exist "%GODOT%" (
  echo Godot 4.7 was not found at %GODOT%
  echo Edit the GODOT line at the top of this file.
  pause
  exit /b 1
)
if not exist data\sky_race_web mkdir data\sky_race_web
if not exist data\sky_race_exe mkdir data\sky_race_exe
"%GODOT%" --headless --path games\sky_race --export-release "Web" ..\..\data\sky_race_web\index.html
copy /y phone_games\game_web\hmd_web.js data\sky_race_web\hmd_web.js >nul
"%GODOT%" --headless --path games\sky_race --export-release "Windows" ..\..\data\sky_race_exe\SkyRace.exe
echo Built data\sky_race_web\ and data\sky_race_exe\SkyRace.exe
