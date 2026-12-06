#!/usr/bin/env python3
"""Split ElevenLabs narration into per-scene audio for `story_video.py --tts eleven`.

ElevenLabs limits one request to ~5,000 characters, so a long story is generated in a few parts
(each part = a run of consecutive scenes joined with spaces). This script aligns each part with
faster-whisper word timestamps, cuts it at the pause between scenes, and writes one wav per scene
into temp/story/eleven/<sha1(narration)[:16]>.wav, where story_video.py picks it up.

    python eleven_split.py --story story.json \
        --part temp/story/eleven/part0.mp3 0-29 \
        --part temp/story/eleven/part1.mp3 30-58 \
        --part temp/story/eleven/part2.mp3 59-88
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "temp" / "story" / "eleven"
SR = 44100


def norm(word: str) -> str:
    return re.sub(r"[^a-z0-9']", "", word.lower().replace("’", "'"))


def scene_key(text: str) -> str:
    return hashlib.sha1(text.encode()).hexdigest()[:16]


def align_part(mp3: Path, texts: list[str]) -> list[tuple[float, float]]:
    """Return (first_word_start, last_word_end) in seconds for every scene text, in order."""
    import pipeline as P

    words = P.transcribe_words(mp3)
    heard = [norm(w["text"]) for w in words]
    spoken, owner = [], []
    for i, t in enumerate(texts):
        for w in t.split():
            n = norm(w)
            if n:
                spoken.append(n)
                owner.append(i)
    sm = difflib.SequenceMatcher(None, spoken, heard, autojunk=False)
    s2h: dict[int, int] = {}
    for a, b, size in sm.get_matching_blocks():
        for k in range(size):
            s2h[a + k] = b + k
    spans: list[tuple[float, float]] = []
    pos = 0
    for i, t in enumerate(texts):
        n = len([w for w in t.split() if norm(w)])
        idx = [s2h[p] for p in range(pos, pos + n) if p in s2h]
        pos += n
        if not idx:
            raise RuntimeError(f"scene {i} of {mp3.name} could not be aligned: {t[:50]!r}")
        spans.append((words[min(idx)]["start"], words[max(idx)]["end"]))
        if len(idx) < 0.8 * n:
            print(f"  warning: only {len(idx)}/{n} words matched in {t[:40]!r}")
    return spans


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--story", default="story.json")
    ap.add_argument("--part", nargs=2, action="append", metavar=("MP3", "FIRST-LAST"), required=True,
                    help="an audio part and the inclusive scene range it covers, e.g. part0.mp3 0-29")
    args = ap.parse_args()

    story = json.loads(Path(args.story).read_text(encoding="utf-8"))
    scenes = [s.get("narration", "").strip() for s in story["scenes"]]   # story_video.py strips too
    OUT.mkdir(parents=True, exist_ok=True)
    done = 0
    for mp3, rng in args.part:
        first, last = (int(x) for x in rng.split("-"))
        mp3 = Path(mp3)
        total = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(mp3)],
                                     capture_output=True, text=True, check=True).stdout)
        texts = scenes[first:last + 1]
        print(f"{mp3.name}: scenes {first}-{last} ({total:.1f}s)")
        texts = [t for t in texts if t]          # silent scenes have no audio (story_video.py skips them too)
        spans = align_part(mp3, texts)
        for j, (t, (start, end)) in enumerate(zip(texts, spans)):
            # cut in the middle of the pause between neighbouring scenes
            lo = 0.0 if j == 0 else (spans[j - 1][1] + start) / 2
            hi = total if j == len(texts) - 1 else (end + spans[j + 1][0]) / 2
            out = OUT / f"{scene_key(t)}.wav"
            subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", f"{max(lo, 0):.3f}", "-to", f"{hi:.3f}", "-i", str(mp3),
                            "-ar", str(SR), "-ac", "1", str(out)], check=True)
            done += 1
    print(f"wrote {done} scene wavs to {OUT}")


if __name__ == "__main__":
    main()
