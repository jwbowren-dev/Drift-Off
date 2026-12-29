# Drift Off Stream Deck button

The installed **Drift Off → Start sleep timer** action launches the original Drift Off executable, starts a configured shutdown countdown, and switches to its corner companion. Each key has its own duration. **Drift Off → 1 hour shutdown** has a distinct clock icon and defaults to 60 minutes.

## Set up a key

1. Restart Stream Deck after installing or updating Drift Off. The local plugin is installed under `%APPDATA%\Elgato\StreamDeck\Plugins\com.driftoff.timer.sdPlugin` when Drift Off starts.
2. Drag **Start sleep timer** from **Drift Off** onto a key.
3. Set **Shutdown after (minutes)** to a whole number from 1 to 1440. The default is 30.
4. Launch the matching updated Drift Off executable once to register it. Then leave the executable path empty to use that path, recorded in `%LOCALAPPDATA%\DriftOffTimer\streamdeck-app-path.txt`. You can also enter the full path to an EXE with an identical SHA-256 digest. To register without opening a window, run the updated EXE with `--stream-deck-register`.

The key passes `--stream-deck-start-minutes N` to Drift Off. An existing Drift Off instance receives the request through the app's local handoff. Pressing the key can replace a running countdown. At zero, Drift Off uses Windows shutdown with force-close behavior, so save work first.

`DriftOff-1.1.3.streamDeckPlugin` is the local installer archive. The source folder beside it is the version bundled into the Drift Off executable. The archive was made locally because the Elgato CLI is not installed. This plugin requires a matching updated EXE. It checks a local capability marker and EXE SHA-256 before starting a timer; an older EXE fails closed and the key shows an alert. The key launch was observed on Stream Deck 7.0.3; plugin connection and profile migration were checked on 8.0.0. This plugin targets SDK 2 and Node 20.
