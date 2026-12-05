@echo off
rem Renders the school game on the NVIDIA GeForce MX130 and streams it to the phone.
rem The game sends its own frames to the encoder ("direct push") instead of window capture.
rem Since the 2026-11-16 driver repair, play_game.bat + start_hmd.bat also render on the MX130
rem (window capture, ~1 frame less delay). This is the alternative. See docs\GPU_NVIDIA.md.
rem   start_hmd_nvidia.bat                  (MX130 + direct push, Quick Sync encode)
rem   start_hmd_nvidia.bat --wifi           (extra options go to the bridge)
cd /d "%~dp0.."
set GODOT=E:\Godot\Godot_v4.7-stable_win64.exe\Godot_v4.7-stable_win64.exe
if not exist "%GODOT%" (
  echo Godot not found at %GODOT% - edit start_hmd_nvidia.bat to point at your Godot 4.7 exe
  pause
  exit /b 1
)
set VK_ADD_DRIVER_FILES=
for /f "delims=" %%F in ('powershell -NoProfile -ExecutionPolicy Bypass -File tools\nvidia_vulkan_icd.ps1') do set VK_ADD_DRIVER_FILES=%%F
if not "%VK_ADD_DRIVER_FILES%"=="" (
  echo NVIDIA Vulkan driver is not registered - adding it for this run: %VK_ADD_DRIVER_FILES%
  echo Reinstall the NVIDIA driver to fix this properly - see docs\GPU_NVIDIA.md
)
set PY=.venv\Scripts\python.exe
if not exist "%PY%" set PY=python

rem --gpu-index 0 = the MX130, 1 = Intel UHD 620
start "" "%GODOT%" --path games\school --gpu-index 0 -- --push
"%PY%" streaming\hmd_bridge.py --adb --open / --video push %*
pause
