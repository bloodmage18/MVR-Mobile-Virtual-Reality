@echo off
rem Opens the desktop app design concepts (demo data only) in an app window.
set "PAGE=%~dp0..\host\admin\concepts\index.html"
for %%I in ("%PAGE%") do set "PAGE=%%~fI"
set "EDGE=%ProgramFiles(x86)%\Microsoft\Edge\Application\msedge.exe"
if not exist "%EDGE%" set "EDGE=%ProgramFiles%\Microsoft\Edge\Application\msedge.exe"
start "" "%EDGE%" --app="file:///%PAGE:\=/%" --window-size=1320,860 --user-data-dir="%~dp0..\data\app_window_concepts"
