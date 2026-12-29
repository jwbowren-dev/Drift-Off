@echo off
setlocal
cd /d "%~dp0"

set "REQUIRED_PYINSTALLER_VERSION=6.22.3"

where py >nul 2>nul
if errorlevel 1 (
  echo Python 3 is required to build Drift Off.
  if not defined CI pause
  exit /b 1
)

for /f "usebackq delims=" %%V in (`py -3 -m PyInstaller --version 2^>nul`) do set "INSTALLED_PYINSTALLER_VERSION=%%V"
if errorlevel 1 (
  echo PyInstaller %REQUIRED_PYINSTALLER_VERSION% is required to build Drift Off.
  echo Install the reviewed version separately, then run this build again.
  if not defined CI pause
  exit /b 1
)

if not "%INSTALLED_PYINSTALLER_VERSION%"=="%REQUIRED_PYINSTALLER_VERSION%" (
  echo Drift Off requires PyInstaller %REQUIRED_PYINSTALLER_VERSION%; found %INSTALLED_PYINSTALLER_VERSION%.
  echo Refusing to build with an unreviewed version.
  if not defined CI pause
  exit /b 1
)

py -3 -B -m unittest -v
if errorlevel 1 (
  echo Tests failed. The EXE was not built.
  if not defined CI pause
  exit /b 1
)

py -3 -m PyInstaller ^
  --noconfirm ^
  --clean ^
  --onefile ^
  --windowed ^
  --name "Drift Off" ^
  --icon "assets\drift-off-v2.ico" ^
  --add-data "assets\dream-sheep.png;assets" ^
  --add-data "assets\drift-off-icon.png;assets" ^
  --add-data "assets\drift-off-v2.ico;assets" ^
  --add-data "assets\moonlit-bedroom-square.png;assets" ^
  --add-data "assets\night-bedroom.png;assets" ^
  --add-data "assets\night-bedroom-wide.png;assets" ^
  --add-data "assets\robot-pose-left-cuddle-companion.png;assets" ^
  --add-data "assets\robot-pose-left-cuddle-main.png;assets" ^
  --add-data "assets\robot-pose-left-dance-companion.png;assets" ^
  --add-data "assets\robot-pose-left-dance-main.png;assets" ^
  --add-data "assets\robot-pose-left-wave-up-companion.png;assets" ^
  --add-data "assets\robot-pose-left-wave-up-main.png;assets" ^
  --add-data "assets\robot-pose-left-wish-companion.png;assets" ^
  --add-data "assets\robot-pose-left-wish-main.png;assets" ^
  --add-data "assets\robot-pose-right-boop-companion.png;assets" ^
  --add-data "assets\robot-pose-right-boop-main.png;assets" ^
  --add-data "assets\robot-pose-right-cuddle-companion.png;assets" ^
  --add-data "assets\robot-pose-right-cuddle-main.png;assets" ^
  --add-data "assets\robot-pose-right-dance-companion.png;assets" ^
  --add-data "assets\robot-pose-right-dance-main.png;assets" ^
  --add-data "assets\robot-pose-right-wave-out-companion.png;assets" ^
  --add-data "assets\robot-pose-right-wave-out-main.png;assets" ^
  --add-data "assets\robot-pose-right-wave-up-companion.png;assets" ^
  --add-data "assets\robot-pose-right-wave-up-main.png;assets" ^
  --add-data "assets\robot-pose-right-wish-companion.png;assets" ^
  --add-data "assets\robot-pose-right-wish-main.png;assets" ^
  --add-data "assets\robot-prop-star-companion.png;assets" ^
  --add-data "assets\robot-prop-star-main.png;assets" ^
  --add-data "assets\robot-rig-antenna-0-companion.png;assets" ^
  --add-data "assets\robot-rig-antenna-0-main.png;assets" ^
  --add-data "assets\robot-rig-antenna-1-companion.png;assets" ^
  --add-data "assets\robot-rig-antenna-1-main.png;assets" ^
  --add-data "assets\robot-rig-antenna-2-companion.png;assets" ^
  --add-data "assets\robot-rig-antenna-2-main.png;assets" ^
  --add-data "assets\robot-rig-antenna-3-companion.png;assets" ^
  --add-data "assets\robot-rig-antenna-3-main.png;assets" ^
  --add-data "assets\robot-rig-antenna-4-companion.png;assets" ^
  --add-data "assets\robot-rig-antenna-4-main.png;assets" ^
  --add-data "assets\robot-rig-antenna-5-companion.png;assets" ^
  --add-data "assets\robot-rig-antenna-5-main.png;assets" ^
  --add-data "assets\robot-rig-antenna-6-companion.png;assets" ^
  --add-data "assets\robot-rig-antenna-6-main.png;assets" ^
  --add-data "assets\robot-rig-arm-left-companion.png;assets" ^
  --add-data "assets\robot-rig-arm-left-main.png;assets" ^
  --add-data "assets\robot-rig-arm-right-companion.png;assets" ^
  --add-data "assets\robot-rig-arm-right-main.png;assets" ^
  --add-data "assets\robot-rig-bed-companion.png;assets" ^
  --add-data "assets\robot-rig-bed-main.png;assets" ^
  --add-data "assets\robot-rig-blanket-companion.png;assets" ^
  --add-data "assets\robot-rig-blanket-main.png;assets" ^
  --add-data "assets\robot-rig-head-0-companion.png;assets" ^
  --add-data "assets\robot-rig-head-0-main.png;assets" ^
  --add-data "assets\robot-rig-head-1-companion.png;assets" ^
  --add-data "assets\robot-rig-head-1-main.png;assets" ^
  --add-data "assets\robot-rig-head-2-companion.png;assets" ^
  --add-data "assets\robot-rig-head-2-main.png;assets" ^
  --add-data "assets\robot-rig-head-3-companion.png;assets" ^
  --add-data "assets\robot-rig-head-3-main.png;assets" ^
  --add-data "assets\robot-rig-head-4-companion.png;assets" ^
  --add-data "assets\robot-rig-head-4-main.png;assets" ^
  --add-data "assets\robot-rig-head-5-companion.png;assets" ^
  --add-data "assets\robot-rig-head-5-main.png;assets" ^
  --add-data "assets\robot-rig-head-6-companion.png;assets" ^
  --add-data "assets\robot-rig-head-6-main.png;assets" ^
  --add-data "assets\robot-rig-torso-companion.png;assets" ^
  --add-data "assets\robot-rig-torso-main.png;assets" ^
  --add-data "assets\sfx\boop.wav;assets\sfx" ^
  --add-data "assets\sfx\cozy.wav;assets\sfx" ^
  --add-data "assets\sfx\cuddle.wav;assets\sfx" ^
  --add-data "assets\sfx\dance.wav;assets\sfx" ^
  --add-data "assets\sfx\tickle.wav;assets\sfx" ^
  --add-data "assets\sfx\wave.wav;assets\sfx" ^
  --add-data "assets\sfx\wish.wav;assets\sfx" ^
  --add-data "streamdeck\com.driftoff.timer.sdPlugin;streamdeck\com.driftoff.timer.sdPlugin" ^
  --version-file version_info.txt ^
  --distpath release ^
  app.py

if errorlevel 1 (
  echo Build failed.
  if not defined CI pause
  exit /b 1
)

echo.
echo Built: %~dp0release\Drift Off.exe
if not defined CI pause
