#!/usr/bin/env python3
"""Zero-cost procedural background music generator.

Composes a 3-track piece (ambient pad chords, subtle bassline, gentle arpeggio)
for a given mood, writes it as a MIDI file with midiutil, and renders it to WAV:

  1. fluidsynth CLI + a General MIDI SoundFont (system one, or a free .sf2 that is
     auto-downloaded into assets/ on first run), or
  2. a pure numpy/scipy additive synth when fluidsynth (or a SoundFont) is not available.

Finally FFmpeg applies a 1.5 s fade-in and a 2.5 s fade-out and trims to the
requested duration.

    python music_gen.py --mood calm --duration 52 --output temp/bg_music.wav
"""
from __future__ import annotations

import argparse
import glob
import os
import random
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ASSETS = ROOT / "assets"
SAMPLE_RATE = 44100
FADE_IN = 1.5
FADE_OUT = 2.5

SOUNDFONT_SEARCH = [
    "/usr/share/sounds/sf2/*.sf2",
    "/usr/share/soundfonts/*.sf2",
    "/usr/share/sounds/sf3/*.sf3",
    "/usr/local/share/soundfonts/*.sf2",
    "/opt/homebrew/share/soundfonts/*.sf2",
    "/usr/share/sounds/sf2/*.sf3",
]
# Free General MIDI SoundFonts, tried in order: TimGM6mb (~6 MB, GPL), then MuseScore General (~40 MB, MIT).
SOUNDFONT_URLS = [
    ("https://sourceforge.net/p/mscore/code/HEAD/tree/trunk/mscore/share/sound/TimGM6mb.sf2?format=raw",
     "TimGM6mb.sf2"),
    ("https://ftp.osuosl.org/pub/musescore/soundfont/MuseScore_General/MuseScore_General.sf3",
     "MuseScore_General.sf3"),
]


# --------------------------------------------------------------------------- #
# Composition
# --------------------------------------------------------------------------- #
CHORD_TYPES = {
    "maj": (0, 4, 7),
    "min": (0, 3, 7),
    "maj7": (0, 4, 7, 11),
    "min7": (0, 3, 7, 10),
    "sus2": (0, 2, 7),
    "add9": (0, 4, 7, 14),
}


@dataclass(frozen=True)
class Mood:
    tempo: int
    # progression as (root MIDI note around C3-C4, chord type); one chord per `chord_beats`
    progression: tuple
    chord_beats: int
    pad_program: int
    bass_program: int
    arp_program: int
    arp_step: float          # beats between arpeggio notes
    arp_pattern: tuple       # indices into the chord's tone ladder
    pad_vel: int
    bass_vel: int
    arp_vel: int
    bass_style: str          # "root" | "pulse" | "walk"


MOODS: dict[str, Mood] = {
    # C major: C - Am - F - G, slow & airy
    "calm": Mood(
        tempo=68,
        progression=((48, "maj7"), (45, "min7"), (41, "maj7"), (43, "sus2")),
        chord_beats=8, pad_program=89, bass_program=32, arp_program=46,
        arp_step=1.0, arp_pattern=(0, 2, 4, 2, 3, 2, 1, 2),
        pad_vel=62, bass_vel=52, arp_vel=48, bass_style="root",
    ),
    # A minor: Am - F - Dm - E, sparse, eerie
    "mysterious": Mood(
        tempo=76,
        progression=((45, "min"), (41, "maj7"), (38, "min7"), (40, "min")),
        chord_beats=8, pad_program=95, bass_program=38, arp_program=98,
        arp_step=1.5, arp_pattern=(0, 3, 1, 4, 2, 5, 3, 1),
        pad_vel=58, bass_vel=50, arp_vel=46, bass_style="root",
    ),
    # G major: G - D - Em - C, driving but still background-friendly
    "energetic": Mood(
        tempo=122,
        progression=((43, "maj"), (38, "maj"), (40, "min7"), (36, "add9")),
        chord_beats=4, pad_program=88, bass_program=39, arp_program=80,
        arp_step=0.5, arp_pattern=(0, 1, 2, 3, 2, 1, 4, 3),
        pad_vel=54, bass_vel=62, arp_vel=44, bass_style="pulse",
    ),
    # D minor: Dm - Bb - F - C, big & slow-building
    "cinematic": Mood(
        tempo=88,
        progression=((38, "min"), (34, "maj7"), (41, "maj"), (36, "sus2")),
        chord_beats=8, pad_program=48, bass_program=43, arp_program=0,
        arp_step=1.0, arp_pattern=(0, 2, 4, 5, 4, 2, 3, 1),
        pad_vel=66, bass_vel=60, arp_vel=46, bass_style="walk",
    ),
}


@dataclass(frozen=True)
class Note:
    track: str          # "pad" | "bass" | "arp"
    pitch: int
    start: float        # beats
    dur: float          # beats
    vel: int


def chord_tones(root: int, quality: str) -> list[int]:
    return [root + i for i in CHORD_TYPES[quality]]


def compose(mood: Mood, duration: float, seed: int = 7) -> list[Note]:
    """Return the note list for a piece that covers `duration` seconds."""
    rng = random.Random(seed)
    total_beats = duration * mood.tempo / 60.0 + mood.chord_beats  # render a little past the end
    notes: list[Note] = []

    beat = 0.0
    chord_idx = 0
    while beat < total_beats:
        root, quality = mood.progression[chord_idx % len(mood.progression)]
        tones = chord_tones(root, quality)
        length = float(mood.chord_beats)

        # Pad: whole chord, lifted an octave, held a hair past the bar so chords overlap softly
        for t in tones:
            notes.append(Note("pad", t + 12, beat, length + 0.75, mood.pad_vel + rng.randint(-3, 3)))

        # Bass
        if mood.bass_style == "root":
            notes.append(Note("bass", root - 12, beat, length - 0.5, mood.bass_vel))
        elif mood.bass_style == "pulse":
            b = beat
            while b < beat + length:
                notes.append(Note("bass", root - 12, b, 0.45, mood.bass_vel - (6 if (b - beat) % 1 else 0)))
                b += 0.5
        else:  # walk: root, then fifth halfway through the bar
            notes.append(Note("bass", root - 12, beat, length / 2 - 0.25, mood.bass_vel))
            notes.append(Note("bass", root - 12 + 7, beat + length / 2, length / 2 - 0.25, mood.bass_vel - 6))

        # Arpeggio over a two-octave ladder of chord tones
        ladder = tones + [t + 12 for t in tones] + [t + 24 for t in tones]
        step = mood.arp_step
        n_steps = int(length / step)
        for k in range(n_steps):
            idx = mood.arp_pattern[k % len(mood.arp_pattern)] % len(ladder)
            vel = mood.arp_vel + rng.randint(-5, 5)
            notes.append(Note("arp", ladder[idx] + 12, beat + k * step, step * 1.6, max(20, vel)))

        beat += length
        chord_idx += 1
    return notes


def write_midi(notes: list[Note], mood: Mood, path: Path) -> None:
    from midiutil import MIDIFile

    midi = MIDIFile(numTracks=3, removeDuplicates=False, deinterleave=False)
    tracks = {
        "pad": (0, 0, mood.pad_program),
        "bass": (1, 1, mood.bass_program),
        "arp": (2, 2, mood.arp_program),
    }
    for name, (trk, chan, prog) in tracks.items():
        midi.addTrackName(trk, 0, f"{name}")
        midi.addTempo(trk, 0, mood.tempo)
        midi.addProgramChange(trk, chan, 0, prog)
    for n in notes:
        trk, chan, _ = tracks[n.track]
        midi.addNote(trk, chan, n.pitch, n.start, n.dur, max(1, min(127, n.vel)))
    with open(path, "wb") as fh:
        midi.writeFile(fh)


# --------------------------------------------------------------------------- #
# Rendering: fluidsynth
# --------------------------------------------------------------------------- #
def find_soundfont() -> Path | None:
    env = os.environ.get("SOUNDFONT")
    if env and Path(env).is_file():
        return Path(env)
    for pattern in [str(ASSETS / "*.sf2"), str(ASSETS / "*.sf3"), *SOUNDFONT_SEARCH]:
        hits = sorted(glob.glob(pattern))
        if hits:
            return Path(hits[0])
    return None


def download_soundfont() -> Path | None:
    import requests

    ASSETS.mkdir(exist_ok=True)
    for url, name in SOUNDFONT_URLS:
        dest = ASSETS / name
        try:
            print(f"[music] downloading SoundFont: {url}")
            with requests.get(url, stream=True, timeout=60) as r:
                r.raise_for_status()
                tmp = dest.with_suffix(".part")
                with open(tmp, "wb") as fh:
                    for chunk in r.iter_content(1 << 16):
                        fh.write(chunk)
            # sanity check: SF2 files are RIFF containers and at least ~1 MB
            with open(tmp, "rb") as fh:
                head = fh.read(12)
            if head[:4] != b"RIFF" or tmp.stat().st_size < 1_000_000:
                tmp.unlink(missing_ok=True)
                print("[music] downloaded file is not a valid SoundFont, trying next mirror")
                continue
            tmp.replace(dest)
            return dest
        except Exception as exc:  # noqa: BLE001 - any network failure just means "try the next one"
            print(f"[music] download failed: {exc}")
    return None


def render_fluidsynth(midi_path: Path, wav_path: Path) -> bool:
    exe = shutil.which("fluidsynth")
    if not exe:
        print("[music] fluidsynth CLI not found")
        return False
    sf = find_soundfont() or download_soundfont()
    if not sf:
        print("[music] no SoundFont available")
        return False
    print(f"[music] rendering with fluidsynth + {sf.name}")
    cmd = [exe, "-ni", "-g", "0.9", "-r", str(SAMPLE_RATE), "-F", str(wav_path), str(sf), str(midi_path)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not wav_path.exists() or wav_path.stat().st_size < 10_000:
        print(f"[music] fluidsynth failed: {res.stderr.strip()[-300:]}")
        return False
    return True


# --------------------------------------------------------------------------- #
# Rendering: numpy/scipy fallback synth
# --------------------------------------------------------------------------- #
def _midi_hz(p: int) -> float:
    return 440.0 * 2.0 ** ((p - 69) / 12.0)


def _voice(track: str, pitch: int, seconds: float, sr: int):
    import numpy as np

    f = _midi_hz(pitch)
    release = {"pad": 1.2, "bass": 0.25, "arp": 0.6}[track]
    n = int((seconds + release) * sr)
    t = np.arange(n) / sr

    if track == "pad":
        # three slightly detuned voices, sine + soft 2nd/3rd harmonics, slow attack
        sig = np.zeros(n)
        for det in (-0.004, 0.0, 0.004):
            ff = f * (1 + det)
            sig += np.sin(2 * np.pi * ff * t) + 0.35 * np.sin(2 * np.pi * 2 * ff * t) + 0.12 * np.sin(2 * np.pi * 3 * ff * t)
        sig /= 3.0
        # gentle slow tremolo for movement
        sig *= 1.0 + 0.06 * np.sin(2 * np.pi * 0.25 * t)
        attack = 0.9
    elif track == "bass":
        sig = np.sin(2 * np.pi * f * t) + 0.45 * np.sin(2 * np.pi * 2 * f * t) + 0.12 * np.sin(2 * np.pi * 3 * f * t)
        sig *= np.exp(-t * 1.2)
        attack = 0.02
    else:  # arp: plucky bell-ish tone
        sig = np.sin(2 * np.pi * f * t) + 0.3 * np.sin(2 * np.pi * 2 * f * t) + 0.08 * np.sin(2 * np.pi * 4.01 * f * t)
        sig *= np.exp(-t * 3.5)
        attack = 0.008

    env = np.ones(n)
    a = max(1, int(attack * sr))
    env[:a] = np.linspace(0, 1, a)
    r = int(release * sr)
    env[n - r:] *= np.linspace(1, 0, r) ** 2
    return (sig * env).astype(np.float32)


def render_numpy(notes: list[Note], mood: Mood, duration: float, wav_path: Path) -> None:
    import numpy as np
    from scipy.io import wavfile
    from scipy.signal import oaconvolve

    print("[music] rendering with built-in numpy/scipy synth")
    sr = SAMPLE_RATE
    spb = 60.0 / mood.tempo
    length = int((duration + 4.0) * sr)
    mix = np.zeros((2, length), dtype=np.float32)
    gain = {"pad": 0.30, "bass": 0.55, "arp": 0.32}
    pan = {"pad": 0.5, "bass": 0.5, "arp": 0.62}  # arp sits slightly right

    cache: dict[tuple, np.ndarray] = {}
    for n in notes:
        start = int(n.start * spb * sr)
        if start >= length:
            continue
        secs = n.dur * spb
        key = (n.track, n.pitch, round(secs, 3))
        if key not in cache:
            cache[key] = _voice(n.track, n.pitch, secs, sr)
        v = cache[key] * (n.vel / 127.0) * gain[n.track]
        end = min(length, start + len(v))
        seg = v[: end - start]
        p = pan[n.track]
        mix[0, start:end] += seg * float(np.cos(p * np.pi / 2))  # equal-power pan
        mix[1, start:end] += seg * float(np.sin(p * np.pi / 2))

    # light synthetic reverb: exponentially decaying noise impulse response (different per channel)
    rng = np.random.default_rng(3)
    ir_len = int(1.6 * sr)
    decay = np.exp(-np.arange(ir_len) / (0.45 * sr))
    for ch in range(2):
        ir = rng.standard_normal(ir_len).astype(np.float32) * decay
        ir /= np.sqrt(np.sum(ir ** 2)) + 1e-9
        wet = oaconvolve(mix[ch], ir.astype(np.float32))[:length].astype(np.float32)
        mix[ch] = 0.78 * mix[ch] + 0.22 * wet

    peak = float(np.max(np.abs(mix))) or 1.0
    mix *= 0.85 / peak
    wavfile.write(str(wav_path), sr, (mix.T * 32767).astype(np.int16))


# --------------------------------------------------------------------------- #
# FFmpeg finishing
# --------------------------------------------------------------------------- #
def finish_with_ffmpeg(src: Path, dst: Path, duration: float) -> None:
    fade_out_start = max(0.0, duration - FADE_OUT)
    af = f"afade=t=in:st=0:d={FADE_IN},afade=t=out:st={fade_out_start:.3f}:d={FADE_OUT}"
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-i", str(src), "-t", f"{duration:.3f}", "-af", af,
        "-ar", str(SAMPLE_RATE), "-ac", "2", "-c:a", "pcm_s16le", str(dst),
    ]
    subprocess.run(cmd, check=True)


# --------------------------------------------------------------------------- #
def generate(mood_name: str, duration: float, output: str | Path) -> Path:
    if mood_name not in MOODS:
        raise ValueError(f"unknown mood {mood_name!r}; choose from {', '.join(MOODS)}")
    if duration <= 0:
        raise ValueError("duration must be > 0")
    mood = MOODS[mood_name]
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)

    notes = compose(mood, duration)
    print(f"[music] mood={mood_name} tempo={mood.tempo}bpm duration={duration:.1f}s notes={len(notes)}")

    with tempfile.TemporaryDirectory() as tmp:
        tmpd = Path(tmp)
        midi_path = tmpd / "bg.mid"
        raw_wav = tmpd / "raw.wav"
        write_midi(notes, mood, midi_path)
        # keep the MIDI next to the wav so it can be inspected / reused
        shutil.copyfile(midi_path, output.with_suffix(".mid"))

        if not render_fluidsynth(midi_path, raw_wav):
            render_numpy(notes, mood, duration, raw_wav)
        finish_with_ffmpeg(raw_wav, output, duration)

    print(f"[music] wrote {output}")
    return output


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--mood", choices=sorted(MOODS), default="calm")
    ap.add_argument("--duration", type=float, required=True, help="length in seconds")
    ap.add_argument("--output", default="temp/bg_music.wav")
    args = ap.parse_args()
    try:
        generate(args.mood, args.duration, args.output)
    except Exception as exc:  # noqa: BLE001
        print(f"[music] ERROR: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
