"""Prepare Drift Off's bot-interaction sound effects from CC0 Kenney packs.

Source packs (downloaded from https://kenney.nl/assets/interface-sounds and
https://kenney.nl/assets/ui-audio, both CC0 1.0 Universal):
  - Kenney Interface Sounds 1.0 (Audio/*.ogg)
  - Kenney UI Audio (Audio/*.ogg)

The script reads OGG source files from a local unpacked-pack directory, trims,
fades, normalises to a gentle -3 dBFS peak, writes 44.1 kHz 16-bit mono PCM WAV
files into assets/sfx/, and keeps the total bundle small. Requires the
`soundfile` and `numpy` packages at build/preparation time only; the runtime
app plays the committed WAVs with winsound.

Usage:
  py -3 tools\\prepare_interaction_sounds.py --source <unpacked kenney dir>
"""

from __future__ import annotations

import argparse
import wave
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parents[1]
TARGET = ROOT / "assets" / "sfx"

# output name -> list of (kenney file, start offset seconds)
MIX = {
    "wave": [("confirmation_002.ogg", 0.0)],
    "cuddle": [("drop_002.ogg", 0.0)],
    "wish": [("glass_004.ogg", 0.0)],
    "cozy": [("bong_001.ogg", 0.0)],
    "boop": [("pluck_001.ogg", 0.0)],
    "dance": [("confirmation_004.ogg", 0.0)],
    "tickle": [("tick_001.ogg", 0.0), ("tick_002.ogg", 0.07), ("tick_004.ogg", 0.14)],
}

SAMPLE_RATE = 44100
PEAK = 0.72  # about -2.9 dBFS


def _load(path: Path) -> np.ndarray:
    data, rate = sf.read(str(path), dtype="float64", always_2d=True)
    if rate != SAMPLE_RATE:
        raise SystemExit(f"{path.name}: expected {SAMPLE_RATE} Hz, got {rate}")
    return data.mean(axis=1)


def _fade(samples: np.ndarray, fade_in: float = 0.004, fade_out: float = 0.025) -> np.ndarray:
    out = samples.copy()
    n_in = max(1, int(SAMPLE_RATE * fade_in))
    n_out = max(1, int(SAMPLE_RATE * fade_out))
    out[: min(n_in, len(out))] *= np.linspace(0.0, 1.0, min(n_in, len(out)))
    out[-min(n_out, len(out)) :] *= np.linspace(1.0, 0.0, min(n_out, len(out)))
    return out


def prepare(source_dir: Path, target_dir: Path) -> list[str]:
    target_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, parts in MIX.items():
        chunks = []
        for filename, offset in parts:
            candidates = list(source_dir.rglob(filename))
            if not candidates:
                raise SystemExit(f"missing source sound {filename} under {source_dir}")
            samples = _load(candidates[0])
            delay = int(offset * SAMPLE_RATE)
            if delay:
                chunks.append(np.zeros(delay))
            chunks.append(samples)
        mixed = np.concatenate(chunks) if chunks else np.zeros(1)
        peak = float(np.max(np.abs(mixed))) or 1.0
        mixed = _fade(mixed * (PEAK / peak))
        pcm = np.clip(np.round(mixed * 32767.0), -32768, 32767).astype("<i2")
        destination = target_dir / f"{name}.wav"
        with wave.open(str(destination), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(SAMPLE_RATE)
            handle.writeframes(pcm.tobytes())
        written.append(destination.name)
        print(f"{destination.name}: {len(pcm) / SAMPLE_RATE:.2f}s, {destination.stat().st_size} bytes")
    return written


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", required=True, help="directory containing the unpacked Kenney OGG files")
    parser.add_argument("--target", default=str(TARGET))
    args = parser.parse_args()
    prepare(Path(args.source), Path(args.target))


if __name__ == "__main__":
    main()
