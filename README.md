# Drift Off

Drift Off is a Windows sleep timer that shuts down your PC when your countdown ends. Set a duration, settle in, and let the little robot keep you company.

![Drift Off main window with a separate countdown ring, robot, and open night sky](design/ui-timer-open-sky-packaged-main.png)

## AI-assisted development warning

This is an AI-assisted, vibe-coded project. Review the source and test it in your own environment before relying on it. The automated checks do not prove that every Windows setup, display scale, sound device, or shutdown path works.

## Download for Windows

**[Download Drift-Off-Windows-x64.exe](https://github.com/jwbowren-dev/Drift-Off/releases/download/v1.1.0%2Bvm.1/Drift-Off-Windows-x64.exe)** from the [Windows VM verified release](https://github.com/jwbowren-dev/Drift-Off/releases/tag/v1.1.0%2Bvm.1). It is a standalone app: no installer or Python setup is needed.

The Windows x64 build is currently unsigned, so Windows may ask you to confirm before running it. Its SHA-256 is `35E273ECAB1A1E0BFB2ACC3E8F104FAA5CF85A7C0915D6E0A440538616BFC13E`.

## What it does

### Stream Deck (local plugin)

The [Stream Deck plugin](streamdeck/README.md) adds a configurable sleep-timer action and a dedicated **1 hour shutdown** action with a clock icon. A key launches the packaged Drift Off EXE, starts its saved duration, and opens the corner companion. Launch Drift Off once to register its EXE path, or set the full path in the key's settings. Each key's duration must be a whole number from 1 to 1,440 minutes.

**Warning:** A key press can replace an active countdown. At zero, Windows shutdown force-closes open apps, so save work first. The current automated checks cover duration validation, the local handoff, plugin connection, and a packaged invalid-duration path. The user observed the one-hour key launch the app and open its corner companion on Stream Deck 7.0.3. Plugin connection and profile migration were checked on Stream Deck 8.0.0. The final one-hour shutdown and other devices remain unverified.

- Choose a preset or make and save a custom timer. Your saved presets are stored at `%LOCALAPPDATA%\DriftOffTimer\presets.json`.
- Watch the countdown and circular progress ring in their own panel above the animated robot. The layout follows the window as it resizes, over an open, moonlit bedroom sky.
- Send an active timer to a transparent corner companion, then reopen the main window when you want it.
- Switch the robot interaction sounds and final-minute night pulse on or off separately. You can also reduce ambient animation.
- Keep the PC awake while the timer runs; the display may still sleep normally.

**Save your work before starting a timer.** At zero, Drift Off asks Windows to shut down and force-closes open apps. Unsaved changes can be lost. Cancelling the timer or closing Drift Off before zero stops its shutdown request.

## Run from source

On Windows, install [Python 3.10 or newer](https://www.python.org/downloads/windows/), download this repository, and run `run.bat`. The app itself needs no third-party Python packages. From PowerShell, you can also run:

```powershell
py -3 app.py
```

To run the tests and build your own Windows EXE:

```powershell
py -3 -B -m unittest -v
py -3 -m pip install pyinstaller==6.22.3
.\build_exe.bat
```

The build script runs the tests and writes `release\Drift Off.exe`.

## Sounds and rights

The seven robot interaction sounds are derived from [Kenney's CC0 audio packs](assets/sfx/CREDITS.md). Their CC0 status applies to those sounds. No code license is included with this repository.
