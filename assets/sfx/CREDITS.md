# Drift Off interaction sounds — sources and license

All seven interaction sounds are derived from **Kenney** interface audio packs released under **Creative Commons Zero (CC0 1.0 Universal)** — free for personal, educational, and commercial use; credit is appreciated but not required. Attribution is given here anyway.

- **Kenney Interface Sounds 1.0** — https://kenney.nl/assets/interface-sounds — created/distributed by Kenney (www.kenney.nl), CC0 1.0 (https://creativecommons.org/publicdomain/zero/1.0/)
- **Kenney UI Audio** — https://kenney.nl/assets/ui-audio — created/distributed by Kenney (www.kenney.nl), CC0 1.0

Packs were downloaded on 2026-12-17 from the official Kenney asset pages (signed download links). The original packs are not redistributed in this repository; only the trimmed WAV derivatives below are bundled.

| App sound | Interaction | Kenney source file | Transform |
|---|---|---|---|
| `wave.wav` | robot waves hello (0) | `confirmation_002.ogg` | mono 44.1 kHz 16-bit, peak -2.9 dBFS, 4 ms/25 ms fades |
| `cuddle.wav` | robot hugs its star pillow (1) | `drop_002.ogg` | same |
| `wish.wav` | bedtime wish / floating star (2) | `glass_004.ogg` | same |
| `cozy.wav` | blanket tuck / cozy mode (3) | `bong_001.ogg` | same |
| `boop.wav` | gentle antenna boop (4) | `pluck_001.ogg` | same |
| `dance.wav` | tiny bedtime dance (5) | `confirmation_004.ogg` | same |
| `tickle.wav` | tickle giggle reaction | `tick_001.ogg` + `tick_002.ogg` + `tick_004.ogg` | three ticks mixed at 0 / 0.07 / 0.14 s, then same |

Reproduce with `tools/prepare_interaction_sounds.py --source <unpacked Kenney Interface Sounds directory>` (preparation-time dependencies: `soundfile`, `numpy`; the runtime app only uses the standard-library `winsound` on the committed WAV files).

The app plays these asynchronously through `winsound.PlaySound(..., SND_FILENAME | SND_ASYNC | SND_NODEFAULT)` when a bot reaction or tickle starts, and offers a "Play gentle robot sounds" checkbox to mute them. Missing files or a non-Windows host degrade silently. The final-minute rising night pulse remains a separate generated sound controlled by "Play a soft rising night pulse".
