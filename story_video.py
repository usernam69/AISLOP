#!/usr/bin/env python3
"""Procedural animated "What If" story video generator (16:9, long-form).

story.json (written by Claude, see CLAUDE.md) -> per-scene voiceover -> animated scenes rendered in real 3D
with three.js in headless Chromium (story3d/), or drawn in 2D with Pillow (--look 2d) + sound effects -> captions (faster-whisper) + ducked music -> output/final_story.mp4 and a thumbnail.

    python story_video.py                       # full render of story.json
    python story_video.py --limit 6 --scale 0.5 # quick preview of the first 6 scenes at 960x540
    python story_video.py --tts espeak          # offline test voice (no edge-tts / internet)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import multiprocessing as mp
import os
import random
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw

import story_art as A
from story_art import GROUND_Y, H, W

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "temp" / "story"
VERSION = "3"           # bump to invalidate cached scene clips (3 = smug faces lip-sync)
PARALLAX = 0.6          # far backdrop moves this fraction of the camera motion
SR = 44100


def log(msg: str) -> None:
    print(msg, flush=True)


# --------------------------------------------------------------------------- #
# Story loading
# --------------------------------------------------------------------------- #
DEFAULT_HERO = {"narrator": True, "skin": "#f2c9a0", "hair": "spiky", "hair_color": "#2b2b3a",
                "shirt": "#3b82f6", "pants": "#1f2937", "accessory": "glasses"}


def load_story(path: Path) -> dict:
    if not path.exists():
        sys.exit(f"{path} not found. Ask Claude to write it (see CLAUDE.md) or copy story.example.json.")
    st = json.loads(path.read_text(encoding="utf-8"))
    for k in ("title", "scenes"):
        if k not in st:
            sys.exit(f"story.json is missing '{k}'")
    if not st["scenes"]:
        sys.exit("story.json has no scenes")
    st.setdefault("characters", {"hero": DEFAULT_HERO})
    st.setdefault("mood", "cinematic")
    st.setdefault("description", "")
    st.setdefault("tags", [])
    # continuity: scenes inherit set/time/chars from the previous scene unless they override them
    prev: dict = {"set": "city", "time": "day", "chars": []}
    for i, sc in enumerate(st["scenes"]):
        for k in ("set", "time", "chars"):
            if k not in sc:
                sc[k] = prev[k]
        for ch in sc["chars"]:
            if ch["id"] not in st["characters"]:
                sys.exit(f"scene {i + 1}: unknown character {ch['id']!r}")
        sc.setdefault("narration", "")
        for ln in sc.get("lines", []):
            who = ln.get("who")
            if who and who not in st["characters"] and not ln.get("voice"):
                sys.exit(f"scene {i + 1}: line by unknown character {who!r} (define it or give the line a \"voice\")")
        if sc.get("lines") and " ".join(ln.get("text", "") for ln in sc["lines"]).split() != sc["narration"].split():
            log(f"    warning: scene {i + 1}: `lines` do not add up to `narration` (other voice engines read `narration`)")
        prev = sc
    return st


# --------------------------------------------------------------------------- #
# Voice
# --------------------------------------------------------------------------- #
def decode(path: Path, sr: int) -> np.ndarray:
    res = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"],
                         capture_output=True)
    if res.returncode:
        raise RuntimeError(f"cannot decode {path}: {res.stderr.decode(errors='replace')[-200:]}")
    return np.frombuffer(res.stdout, np.float32).copy()


_PIPER = None
PIPER_VOICE = "en/en_US/ryan/high/en_US-ryan-high"      # free local neural voice (rhasspy/piper-voices)


def piper_synth(text: str, out: Path) -> None:
    """Offline neural TTS with Piper; downloads the voice into assets/voices on first use."""
    global _PIPER
    import wave
    if _PIPER is None:
        from huggingface_hub import hf_hub_download
        from piper import PiperVoice
        files = [hf_hub_download("rhasspy/piper-voices", PIPER_VOICE + ext, local_dir=str(ROOT / "assets" / "voices"))
                 for ext in (".onnx", ".onnx.json")]
        _PIPER = PiperVoice.load(files[0])
    from piper import SynthesisConfig
    with wave.open(str(out), "wb") as wf:
        _PIPER.synthesize_wav(text, wf, syn_config=SynthesisConfig(length_scale=0.97, noise_scale=0.6, noise_w_scale=0.7))


_KOKORO = None
KOKORO_DIR = ROOT / "assets" / "voices" / "kokoro"
KOKORO_URL = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
KOKORO_FILES = ("kokoro-v1.0.onnx", "voices-v1.0.bin")


def kokoro_synth(text: str, voice: str, out: Path) -> None:
    """Free local neural TTS (Kokoro-82M via onnxruntime); downloads the ~350 MB model on first use."""
    global _KOKORO
    if _KOKORO is None:
        import requests
        from kokoro_onnx import Kokoro
        KOKORO_DIR.mkdir(parents=True, exist_ok=True)
        for name in KOKORO_FILES:
            dest = KOKORO_DIR / name
            if not dest.exists():
                log(f"    downloading {name} ...")
                part = dest.with_suffix(".part")
                with requests.get(KOKORO_URL + name, stream=True, timeout=60) as r:
                    r.raise_for_status()
                    with open(part, "wb") as fh:
                        for chunk in r.iter_content(1 << 20):
                            fh.write(chunk)
                part.replace(dest)
        _KOKORO = Kokoro(str(KOKORO_DIR / KOKORO_FILES[0]), str(KOKORO_DIR / KOKORO_FILES[1]))
    from scipy.io import wavfile
    samples, sr = _KOKORO.create(text, voice=voice, speed=1.0, lang="en-us")
    wavfile.write(str(out), sr, np.asarray(samples, np.float32))


def tts_scene(text: str, voice: str, rate: str, engine: str) -> Path:
    """Return a cached 44.1 kHz mono wav of `text`."""
    if engine == "eleven":
        # pre-generated ElevenLabs narration, split per scene by eleven_split.py; used in place (not copied
        # into the cache) so re-generating it with another voice is picked up on the next render
        src = WORK / "eleven" / f"{hashlib.sha1(text.encode()).hexdigest()[:16]}.wav"
        if not src.exists():
            raise SystemExit(f"no ElevenLabs audio for {text[:50]!r}; generate it and run eleven_split.py first")
        return src
    if engine == "piper":
        voice = PIPER_VOICE
    key = hashlib.sha1(f"{engine}|{voice}|{rate}|{text}".encode()).hexdigest()[:16]
    cache = WORK / "tts"
    cache.mkdir(parents=True, exist_ok=True)
    wav = cache / f"{key}.wav"
    if wav.exists() and wav.stat().st_size > 2000:
        return wav
    raw = cache / f"{key}.raw"
    if engine == "kokoro":
        kokoro_synth(text, voice, raw)
    elif engine == "piper":
        piper_synth(text, raw)
    elif engine == "espeak":
        subprocess.run(["espeak-ng", "-v", "en-us", "-s", "165", "-w", str(raw), text], check=True)
    else:
        import asyncio

        import edge_tts

        last = None
        for attempt in range(4):
            try:
                asyncio.run(edge_tts.Communicate(text, voice, rate=rate).save(str(raw)))
                if raw.exists() and raw.stat().st_size > 1000:
                    break
            except Exception as exc:  # noqa: BLE001 - retry network hiccups
                last = exc
                import time
                time.sleep(1.5 * (attempt + 1))
        else:
            raise RuntimeError(f"edge-tts failed for {text[:40]!r}: {last}")
    subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", str(raw), "-ar", str(SR), "-ac", "1", str(wav)], check=True)
    raw.unlink(missing_ok=True)
    return wav


LINE_GAP = 0.18      # seconds of silence between voices inside one scene


def scene_audio(sc: dict, voice: str, rate: str, engine: str, characters: dict) -> tuple[Path | None, list]:
    """Voice one scene. Returns (wav, segments) with segments = [(start_s, end_s, who)], who = character id or None.

    With `lines` in the scene and the kokoro engine, every line is voiced by its speaker (`who` -> that
    character's `voice`, or a per-line `voice`; no `who` = the narrator) and the parts are joined with short
    pauses. Other engines have one voice, so they read the plain `narration`.
    """
    text = sc["narration"].strip()
    lines = [ln for ln in sc.get("lines", []) if ln.get("text", "").strip()]
    if not text and not lines:
        return None, []
    if not lines or engine != "kokoro":
        return tts_scene(text or " ".join(ln["text"].strip() for ln in lines), voice, rate, engine), [(0.0, 1e9, None)]
    parts, segs, cast, t = [], [], [], 0.0
    gap = np.zeros(int(LINE_GAP * SR), np.float32)
    from scipy.io import wavfile
    for k, ln in enumerate(lines):
        who = ln.get("who")
        v = ln.get("voice") or (characters.get(who, {}).get("voice") if who else None) or voice
        cast.append([ln["text"].strip(), v])
        wav = tts_scene(ln["text"].strip(), v, rate, engine)
        a = decode(wav, SR)
        if k:
            parts.append(gap)
            t += LINE_GAP
        parts.append(a)
        segs.append((t, t + len(a) / SR, who))
        t += len(a) / SR
    key = hashlib.sha1(json.dumps([engine, rate, LINE_GAP, cast]).encode()).hexdigest()[:16]
    out = WORK / "tts" / f"multi_{key}.wav"
    if not out.exists():
        wavfile.write(str(out), SR, np.concatenate(parts).astype(np.float32))
    return out, segs


def frame_speakers(segs: list, frames: int, fps: int, default) -> list:
    """Who lip-syncs on every frame: the speaker of the line being spoken (narrator lines -> `default`)."""
    out = []
    for f in range(frames):
        t = f / fps
        who = next((w for a, b, w in segs if a - 0.05 <= t < b + 0.1), None)
        out.append(who if who is not None else default)
    return out


def mouth_levels(audio16k: np.ndarray, frames: int, fps: int) -> list[int]:
    if len(audio16k) == 0:
        return [0] * frames
    spf = 16000 / fps
    rms = []
    for f in range(frames):
        seg = audio16k[int(f * spf):int((f + 1) * spf)]
        rms.append(float(np.sqrt(np.mean(seg ** 2))) if len(seg) else 0.0)
    ref = (np.percentile(rms, 92) + 1e-6)
    return [0 if r / ref < 0.16 else 1 if r / ref < 0.55 else 2 for r in rms]


# --------------------------------------------------------------------------- #
# Scene rendering
# --------------------------------------------------------------------------- #
def smooth(u: float) -> float:
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


def camera_box(kind: str, u: float, t: float, shake: float, seed: int):
    zoom, cx, cy = 1.0, W / 2, H / 2
    if kind in (None, "", "zoom_in"):
        zoom = 1.0 + 0.10 * u
    elif kind == "zoom_out":
        zoom = 1.12 - 0.12 * u
    elif kind == "pan_left":
        zoom, cx = 1.10, W / 2 + 80 * (1 - 2 * u)
    elif kind == "pan_right":
        zoom, cx = 1.10, W / 2 - 80 * (1 - 2 * u)
    elif kind == "punch_in":
        zoom = 1.0 + 0.2 * smooth(t / 0.25) + 0.05 * u
    elif kind == "rise":
        zoom, cy = 1.12, H / 2 + 60 * (1 - 2 * u)
    elif kind == "static":
        zoom = 1.0
    elif kind == "shake":
        zoom, shake = 1.04, max(shake, 12.0)
    if shake:      # the crop needs room to move, or the clamp below cancels the shake (e.g. at zoom 1.0)
        zoom = max(zoom, 1 + 2.5 * shake / H)
        r = random.Random(seed)
        cx += r.uniform(-shake, shake)
        cy += r.uniform(-shake, shake)
    w, h = W / zoom, H / zoom
    l = min(max(cx - w / 2, 0), W - w)
    tp = min(max(cy - h / 2, 0), H - h)
    return (l, tp, l + w, tp + h)


def hexcolor(c, default=(255, 255, 255)):
    return A.rgb(c) if c else default


def _cover(mask: Image.Image | None, src: Image.Image, pos) -> None:
    """Mark where a sprite sits, so the slower far backdrop never shows through it (parallax)."""
    if mask is not None:
        mask.paste(255, (int(pos[0]), int(pos[1])), src.getchannel("A"))


def draw_character(world: Image.Image, mask, spec: dict, ch: dict, t: float, u: float, mouth: int, speaking: bool):
    x = ch.get("x", 0.5)
    if "to_x" in ch:
        x = x + (ch["to_x"] - x) * smooth(u)
    pose = ch.get("pose") or ("walk" if "to_x" in ch else "idle")
    emo = ch.get("emotion", "neutral")
    fx = tuple(ch.get("fx", ()))
    sc = ch.get("scale", 1.2)
    et = t
    # entrances
    if ch.get("enter") == "pop":
        sc *= min(1.0, 0.1 + 1.1 * smooth(et / 0.3)) if et < 0.3 else 1.0
    drop = 0.0
    if ch.get("enter") == "drop" and et < 0.35:
        drop = -(1 - smooth(et / 0.35)) * 900
    if "big" in fx:
        sc *= 1.6
    sprite = A.character_sprite(spec, pose, emo, t, mouth if speaking else 0, fx)
    if sc != 1.0 and sc > 0.02:
        sprite = sprite.resize((max(1, int(sprite.width * sc)), max(1, int(sprite.height * sc))), Image.BILINEAR)
    if ch.get("rot"):
        sprite = sprite.rotate(ch["rot"], expand=True, resample=Image.BILINEAR)
    if ch.get("flip"):
        sprite = sprite.transpose(Image.FLIP_LEFT_RIGHT)
    fx_px, fy_px = x * W, ch.get("y", GROUND_Y + 25) + drop
    ox, oy = A.FEET[0] * sc, A.FEET[1] * sc
    if ch.get("rot"):
        ox, oy = sprite.width / 2, sprite.height * 0.62
    pos = (int(fx_px - ox), int(fy_px - oy))
    shadow = A.shadow_sprite()
    if not ch.get("rot"):
        sh = shadow.resize((int(shadow.width * sc), int(shadow.height * sc)))
        world.paste(sh, (int(fx_px - sh.width / 2), int(GROUND_Y + 25 - sh.height / 2 + 10)), sh)
        _cover(mask, sh, (int(fx_px - sh.width / 2), int(GROUND_Y + 25 - sh.height / 2 + 10)))
    if ch.get("aura"):
        col = hexcolor(ch["aura"], (255, 220, 80))
        au = A.aura(col)
        pulse = 1.0 + 0.08 * math.sin(t * 6)
        au = au.resize((int(au.width * pulse * sc), int(au.height * pulse * sc)))
        world.paste(au, (int(fx_px - au.width / 2), int(fy_px - 250 * sc - au.height / 2)), au)
        _cover(mask, au, (int(fx_px - au.width / 2), int(fy_px - 250 * sc - au.height / 2)))
    world.paste(sprite, pos, sprite)
    _cover(mask, sprite, pos)
    if ch.get("label"):
        d = ImageDraw.Draw(world)
        f = A.font(46)
        d.text((fx_px, fy_px - 560 * sc), ch["label"], font=f, anchor="mm", fill=(255, 255, 255), stroke_width=6, stroke_fill=A.INK)
        if mask is not None:
            ImageDraw.Draw(mask).text((fx_px, fy_px - 560 * sc), ch["label"], font=f, anchor="mm", fill=255, stroke_width=6, stroke_fill=255)


def draw_prop(world: Image.Image, mask, p: dict, t: float):
    kind = p.get("kind", "star")
    if t < p.get("at", 0.0):
        return
    size = p.get("size", 1.0)
    aq = int(t * 12) % 24 if kind in A.PROP_ANIM_FRAMES else 0
    sp = A.prop_sprite(kind, aq, p.get("color", ""))
    anim = p.get("anim", "float")
    if anim == "pulse":
        size *= 1 + 0.1 * math.sin(t * 6)
    appear = min(1.0, (t - p.get("at", 0.0)) / 0.2)
    size *= 0.3 + 0.7 * smooth(appear)
    px, py = p.get("x", 0.5) * W, p.get("y", 0.4) * H
    if anim == "float":
        py += math.sin(t * 2.2 + px) * 14
    w = max(2, int(sp.width * size * 1.6))
    sp = sp.resize((w, w), Image.BILINEAR)
    if anim == "spin":
        sp = sp.rotate((t * 120) % 360, resample=Image.BILINEAR)
    if p.get("flip"):
        sp = sp.transpose(Image.FLIP_LEFT_RIGHT)
    world.paste(sp, (int(px - sp.width / 2), int(py - sp.height / 2)), sp)
    _cover(mask, sp, (int(px - sp.width / 2), int(py - sp.height / 2)))


def parallax(world: Image.Image, mask: Image.Image, bg_key: tuple, box) -> Image.Image:
    """Crop the near layer (ground + characters) with the camera box and the far backdrop with a box that
    moves only PARALLAX as much, pinned so both meet at the horizon; the far layer is slightly blurred."""
    l, tp, r, b = box
    z = W / (r - l)
    near = world.resize((W, H), Image.BILINEAR, box=box)
    zb = 1 + (z - 1) * PARALLAX
    wb, hb = W / zb, H / zb
    horizon = A.HORIZON.get(bg_key[0], GROUND_Y)
    ys = (horizon - tp) * z                                  # screen row of the horizon
    cxb = W / 2 + ((l + r) / 2 - W / 2) * PARALLAX
    lb = min(max(cxb - wb / 2, 0), W - wb)
    tb = min(max(horizon - ys / zb, -A.FAR_PAD), H + A.FAR_PAD - hb)
    far = A.far_layer(*bg_key).resize((W, H), Image.BILINEAR, box=(lb, tb + A.FAR_PAD, lb + wb, tb + A.FAR_PAD + hb))
    m = mask.resize((W, H), Image.BILINEAR, box=box)
    ground = Image.new("L", (W, H), 0)
    if ys < H:
        ImageDraw.Draw(ground).rectangle([0, max(0, int(ys)), W, H], fill=255)
    return Image.composite(near, far, ImageChops.lighter(m, ground))


def compose_frame(job: dict, f: int) -> Image.Image:
    sc, st_chars, fps = job["scene"], job["characters"], job["fps"]
    n = job["frames"]
    t, u = f / fps, f / max(1, n - 1)
    bg_key = (sc["set"], sc.get("time", "day"), sc.get("bg_seed", 1))
    world = A.make_background(*bg_key).copy()
    mask = Image.new("L", (W, H), 0)          # where characters/props sit (they move with the near layer)

    for p in sc.get("props", []):
        if not p.get("front"):
            draw_prop(world, mask, p, t)
    speaker = job["speakers"][min(f, len(job["speakers"]) - 1)] if job.get("speakers") else None
    mouth = job["mouth"][min(f, len(job["mouth"]) - 1)] if job["mouth"] else 0
    for ch in sc["chars"]:
        draw_character(world, mask, st_chars[ch["id"]], ch, t, u, mouth, ch["id"] == speaker)
    for p in sc.get("props", []):
        if p.get("front"):
            draw_prop(world, mask, p, t)

    shake = 0.0
    for fxn in sc.get("fx", []):
        if fxn == "shake":
            shake = 14.0
        elif fxn == "quake":
            shake = 6.0 + 20 * math.exp(-t * 1.5)
    box = camera_box(sc.get("camera"), u, t, shake, f)
    frame = parallax(world, mask, bg_key, box)
    if sc.get("particles"):
        ov = A.particles(sc["particles"], t, job["idx"] + 1)
        frame.paste(ov, (0, 0), ov)

    if "tint" in sc:
        frame = Image.blend(frame, Image.new("RGB", (W, H), hexcolor(sc["tint"])), sc.get("tint_alpha", 0.2))
    vg = A.vignette()
    frame.paste(vg, (0, 0), vg)
    if "speedlines" in sc.get("fx", []):
        sl = A.speed_lines(f)
        frame.paste(sl, (0, 0), sl)
    texts = sc.get("texts") or ([sc["text"]] if sc.get("text") else [])
    for tx in texts:
        card = A.title_card(tx["text"], t - tx.get("at", 0.2), tx.get("style", "slam"), hexcolor(tx.get("color"), (255, 226, 60)),
                            tx.get("size", 170), tx.get("y", 190))
        if card is not None:
            frame.paste(card, (0, 0), card)
    if "flash" in sc.get("fx", []):
        ft = t - sc.get("flash_at", 0.0)
        if 0 <= ft < 0.45:
            frame = Image.blend(frame, Image.new("RGB", (W, H), (255, 255, 255)), 0.9 * (1 - ft / 0.45))
    if sc.get("fade_in") and t < 0.6:
        frame = Image.blend(frame, Image.new("RGB", (W, H)), 1 - t / 0.6)
    if sc.get("fade_out") and t > n / fps - 0.8:
        frame = Image.blend(frame, Image.new("RGB", (W, H)), min(1.0, (t - (n / fps - 0.8)) / 0.8))
    return frame


# --------------------------------------------------------------------------- #
# 3D rendering (story3d/render.mjs: three.js in headless Chromium)
# --------------------------------------------------------------------------- #
STORY3D = ROOT / "story3d"


def look_version(look: str) -> str:
    """Cache key part: the 3D clips depend on the JavaScript sources, so hash them."""
    if look == "2d":
        return VERSION
    return "3d-" + hashlib.sha1(b"".join(p.read_bytes() for p in sorted(STORY3D.glob("*.*js")))).hexdigest()[:12]


def check_3d() -> None:
    if not shutil.which("node"):
        sys.exit("The 3D look needs Node.js 18+ (https://nodejs.org). Install it, or use --look 2d.")
    if not (STORY3D / "node_modules" / "three").exists():
        log("    installing three.js (first run only)")
        subprocess.run([shutil.which("npm") or "npm", "install", "--no-audit", "--no-fund"], cwd=STORY3D, check=True)


def render_3d(jobs: list[dict], workers: int, progress=None) -> None:
    """Render jobs with `workers` persistent node processes; one crashed browser is restarted per job."""
    import queue
    import threading
    todo: queue.Queue = queue.Queue()
    for j in jobs:
        todo.put(j)
    errors: list[str] = []

    def start():
        p = subprocess.Popen(["node", str(STORY3D / "render.mjs")], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             text=True, encoding="utf-8", cwd=STORY3D)
        first = p.stdout.readline().strip()
        if first != "READY":
            p.kill()
            raise RuntimeError(f"3D renderer did not start: {first or 'no output'} "
                               "(is Playwright's Chromium installed? cd story3d && npm i playwright && npx playwright install chromium)")
        return p

    def work():
        proc = None
        try:
            while not errors:
                try:
                    job = todo.get_nowait()
                except queue.Empty:
                    break
                for attempt in range(2):
                    if proc is None or proc.poll() is not None:
                        proc = start()
                    line = ""
                    try:
                        proc.stdin.write(json.dumps(job) + "\n")
                        proc.stdin.flush()
                        line = proc.stdout.readline().strip()
                    except OSError:
                        pass
                    if line.startswith("OK"):
                        break
                    proc.kill()
                    proc.wait()
                    proc = None
                    if attempt:
                        raise RuntimeError(f"scene {job['idx'] + 1}: {line or 'renderer crashed'}")
                if progress:
                    progress(job)
        except Exception as exc:  # noqa: BLE001 - reported by the main thread
            errors.append(str(exc))
        finally:
            if proc is not None and proc.poll() is None:
                proc.stdin.close()
                try:
                    proc.wait(timeout=20)
                except subprocess.TimeoutExpired:
                    proc.kill()

    threads = [threading.Thread(target=work) for _ in range(max(1, min(workers, len(jobs))))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    if errors:
        sys.exit("3D render failed: " + errors[0])


def render_scene(job: dict) -> str:
    out = Path(job["out"])
    if out.exists() and out.stat().st_size > 1000:
        return f"{job['idx'] + 1} (cached)"
    A._character_sprite.cache_clear()      # sprites are ~2 MB each; keep worker memory bounded
    A.prop_sprite.cache_clear()
    A._text_block.cache_clear()
    ow, oh = job["size"]
    tmp = out.with_suffix(".part.mp4")
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{ow}x{oh}",
           "-r", str(job["fps"]), "-i", "-", "-c:v", "libx264", "-preset", "ultrafast", "-crf", "16", "-pix_fmt", "yuv420p", str(tmp)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for f in range(job["frames"]):
            img = compose_frame(job, f)
            if (ow, oh) != (W, H):
                img = img.resize((ow, oh), Image.BILINEAR)
            proc.stdin.write(img.tobytes())
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait():
            raise RuntimeError(f"ffmpeg failed on scene {job['idx'] + 1}: {err[-400:]}")
    except BrokenPipeError:
        raise RuntimeError(f"ffmpeg died on scene {job['idx'] + 1}: {proc.stderr.read().decode(errors='replace')[-400:]}")
    tmp.replace(out)
    return f"{job['idx'] + 1}"


# --------------------------------------------------------------------------- #
# Sound effects
# --------------------------------------------------------------------------- #
def sfx_wave(name: str) -> np.ndarray:
    rng = np.random.default_rng(5)
    if name == "impact":
        t = np.arange(int(0.7 * SR)) / SR
        w = np.sin(2 * np.pi * (60 - 25 * np.minimum(t, 0.3) / 0.3) * t) * np.exp(-t * 6)
        n = rng.standard_normal(len(t)) * np.exp(-t * 40) * 0.5
        return (w + n) * 0.9
    if name == "boom":
        t = np.arange(int(2.0 * SR)) / SR
        return (np.sin(2 * np.pi * 42 * t) * np.exp(-t * 2.2) + rng.standard_normal(len(t)) * np.exp(-t * 12) * 0.4) * 0.9
    if name == "ding":
        t = np.arange(int(1.0 * SR)) / SR
        return (np.sin(2 * np.pi * 1318.5 * t) + 0.4 * np.sin(2 * np.pi * 2637 * t)) * np.exp(-t * 4.5) * 0.35
    if name == "rise":
        t = np.arange(int(1.6 * SR)) / SR
        f = 180 * (2400 / 180) ** (t / 1.6)
        return np.sin(2 * np.pi * np.cumsum(f) / SR) * (t / 1.6) ** 2 * 0.3
    # whoosh
    n = int(0.55 * SR)
    noise = rng.standard_normal(n)
    k = np.ones(24) / 24
    noise = np.convolve(noise, k, mode="same")
    env = np.sin(np.linspace(0, np.pi, n)) ** 2
    return noise * env * 2.2


def build_sfx(events: list[tuple[float, str]], total: float) -> np.ndarray:
    buf = np.zeros(int(total * SR) + SR * 3, np.float32)
    cache: dict[str, np.ndarray] = {}
    for t, name in events:
        w = cache.setdefault(name, sfx_wave(name).astype(np.float32))
        s = int(t * SR)
        if s < len(buf):
            seg = w[: len(buf) - s]
            buf[s:s + len(seg)] += seg
    return buf[: int(total * SR)]


def scene_sfx(sc: dict, start: float, first: bool) -> list[tuple[float, str]]:
    ev: list[tuple[float, str]] = []
    if not first and sc.get("camera") in ("punch_in",) or "speedlines" in sc.get("fx", []):
        ev.append((start, "whoosh"))
    for tx in (sc.get("texts") or ([sc["text"]] if sc.get("text") else [])):
        if tx.get("style", "slam") == "slam":
            ev.append((start + tx.get("at", 0.2), "impact"))
        else:
            ev.append((start + tx.get("at", 0.2), "ding"))
    if "flash" in sc.get("fx", []):
        ev.append((start + sc.get("flash_at", 0.0), "boom"))
    for item in sc.get("sfx", []):
        name, at = (item, 0.0) if isinstance(item, str) else (item[0], item[1])
        ev.append((start + at, name))
    return ev


# --------------------------------------------------------------------------- #
# Captions
# --------------------------------------------------------------------------- #
def build_story_ass(words: list[dict], path: Path) -> None:
    import pipeline as P

    font_name = os.environ.get("CAPTION_FONT", "Arial")
    lines = ["[Script Info]", "ScriptType: v4.00+", f"PlayResX: {W}", f"PlayResY: {H}", "WrapStyle: 0",
             "ScaledBorderAndShadow: yes", "", "[V4+ Styles]",
             "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,"
             "StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding",
             f"Style: Default,{font_name},62,&H00FFFFFF,&H000000FF,&H00101018,&H00000000,-1,0,0,0,100,100,0,0,1,6,2,2,160,160,48,1",
             "", "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text"]
    groups = P.group_words(words, 4, 7)
    for gi, g in enumerate(groups):
        end = g[-1]["end"] + 0.1
        if gi + 1 < len(groups):
            end = min(end, groups[gi + 1][0]["start"])
        text = " ".join(P.ass_escape(w["text"]) for w in g)
        lines.append(f"Dialogue: 0,{P.ass_time(g[0]['start'])},{P.ass_time(end)},Default,,0,0,0,,{text}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #
def make_thumbnail(story: dict, jobs: list[dict], out: Path, look: str) -> None:
    idx = min(len(jobs) - 1, int(story.get("thumbnail_scene", 1)))
    job = dict(jobs[idx])
    f = min(job["frames"] - 1, int(job["fps"] * 1.2))
    if look == "3d":
        png = WORK / "thumb.png"
        render_3d([{**job, "still": f, "size": [1920, 1080], "out": str(png)}], 1)
        frame = Image.open(png).convert("RGB").resize((1280, 720), Image.LANCZOS)
    else:
        frame = compose_frame(job, f).resize((1280, 720), Image.LANCZOS)
    text = story.get("thumbnail_text") or story["title"]
    words = text.upper().split()
    mid = (len(words) + 1) // 2
    rows = [" ".join(words[:mid]), " ".join(words[mid:])] if len(words) > 2 else [" ".join(words)]
    d = ImageDraw.Draw(frame)
    y = 90
    if look == "3d":        # one row along the bottom, so faces and props stay visible
        rows, y = [" ".join(words)], 550
    for i, row in enumerate(rows):
        if not row:
            continue
        fnt, _ = A._fit_font(row, 150, 1180)
        A.extrude_text(d, (640, y + 60), row, fnt, (255, 226, 60) if i == 0 else (255, 255, 255), 12, scale=0.9)
        y += 150
    out.parent.mkdir(parents=True, exist_ok=True)
    frame.save(out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--story", default="story.json")
    ap.add_argument("--tts", choices=["edge", "kokoro", "piper", "espeak", "eleven"], default="edge")
    ap.add_argument("--scale", type=float, default=1.0, help="output scale (0.5 = 960x540 preview)")
    ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--limit", type=int, default=0, help="only the first N scenes (preview)")
    ap.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2))))
    ap.add_argument("--look", choices=["3d", "2d"], default="3d", help="real 3D (three.js) or the older flat cartoon (Pillow)")
    ap.add_argument("--no-captions", action="store_true")
    ap.add_argument("--output", default="output/final_story.mp4")
    ap.add_argument("--upload", action="store_true")
    args = ap.parse_args()

    from dotenv import load_dotenv
    load_dotenv(ROOT / ".env")
    voice = os.environ.get("VOICE_NAME", "").strip() or "en-US-ChristopherNeural"
    story = load_story(ROOT / args.story)
    voice = story.get("voice", voice)
    if args.tts == "kokoro":     # e.g. am_michael, am_fenrir, am_puck (American male), af_heart (American female)
        voice = story.get("kokoro_voice") or os.environ.get("KOKORO_VOICE", "").strip() or "am_michael"
    rate = story.get("rate", "+0%")
    scenes = story["scenes"][: args.limit] if args.limit else story["scenes"]
    fps = args.fps
    ow, oh = int(round(W * args.scale / 2) * 2), int(round(H * args.scale / 2) * 2)
    if args.look == "3d":
        check_3d()
    version = look_version(args.look)
    WORK.mkdir(parents=True, exist_ok=True)
    (WORK / "clips").mkdir(exist_ok=True)

    # 1. voice + timing
    label = {"edge": voice, "kokoro": voice, "piper": PIPER_VOICE.rsplit("/", 1)[-1], "espeak": "en-us", "eleven": "pre-generated"}[args.tts]
    log(f"[1/5] Voiceover ({args.tts}, {label}): {len(scenes)} scenes")
    narrator = next((cid for cid, c in story["characters"].items() if c.get("narrator")), None)
    cast = ", ".join(f"{cid}={c['voice']}" for cid, c in story["characters"].items() if c.get("voice"))
    if args.tts == "kokoro" and cast:
        log(f"    character voices: {cast}")
    jobs, wavs, starts, t0 = [], [], [], 0.0
    for i, sc in enumerate(scenes):
        wav, segs = scene_audio(sc, voice, rate, args.tts, story["characters"])
        dur = (len(decode(wav, 16000)) / 16000 if wav else 0.0)
        frames = max(int(math.ceil((dur + sc.get("pad", 0.45)) * fps)), int(sc.get("hold", 2.0) * fps) if not wav else 0, int(1.2 * fps))
        mouth = mouth_levels(decode(wav, 16000), frames, fps) if wav else []
        speakers = frame_speakers(segs, frames, fps, sc.get("speaker", narrator)) if wav else []
        key = hashlib.sha1(json.dumps([version, i if args.look == "3d" else 0, sc, story["characters"], frames, fps, [ow, oh], mouth, speakers],
                                      sort_keys=True).encode()).hexdigest()[:16]
        jobs.append({"idx": i, "scene": sc, "characters": story["characters"], "frames": frames, "fps": fps, "mouth": mouth,
                     "speakers": speakers,
                     "size": (ow, oh), "out": str(WORK / "clips" / f"{i:03d}_{key}.mp4")})
        wavs.append(wav)
        starts.append(t0)
        t0 += frames / fps
    total = t0
    log(f"    total length {total / 60:.1f} min ({int(total * fps)} frames)")

    # 2. render scene clips in parallel
    log(f"[2/5] Rendering scenes with {args.workers} workers")
    todo = [j for j in jobs if not (Path(j["out"]).exists())]
    log(f"    {len(jobs) - len(todo)} cached, {len(todo)} to render")
    done = 0

    def tick(name) -> None:
        nonlocal done
        done += 1
        if done % 5 == 0 or done == len(todo):
            log(f"    scene {name} done ({done}/{len(todo)})")

    if args.look == "3d":
        if todo:
            render_3d(todo, args.workers, lambda j: tick(j["idx"] + 1))
    else:
        from concurrent.futures import ProcessPoolExecutor, as_completed
        # (a dead worker raises BrokenProcessPool here instead of hanging forever like multiprocessing.Pool)
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            for fut in as_completed([pool.submit(render_scene, j) for j in todo]):
                tick(fut.result())

    # 3. audio: voice track, sfx, ducked music
    log("[3/5] Audio mix")
    from scipy.io import wavfile

    import music_gen

    N = int(total * SR)
    voice_track = np.zeros(N + SR, np.float32)
    sfx_events: list[tuple[float, str]] = []
    for i, (sc, wav) in enumerate(zip(scenes, wavs)):
        if wav:
            a = decode(wav, SR)
            s = int(starts[i] * SR)
            voice_track[s:s + len(a)] += a[: len(voice_track) - s]
        sfx_events += scene_sfx(sc, starts[i], i == 0)
    voice_track = voice_track[:N]
    music_wav = WORK / "music.wav"
    music_gen.generate(story["mood"], total, music_wav)
    _, m = wavfile.read(str(music_wav))
    m = (m.astype(np.float32) / 32768.0).mean(axis=1) if m.ndim == 2 else m.astype(np.float32) / 32768.0
    m = np.pad(m, (0, max(0, N - len(m))))[:N]
    env = np.convolve(np.abs(voice_track), np.ones(int(0.12 * SR)) / int(0.12 * SR), mode="same")
    env = np.clip(env / (np.percentile(env, 95) + 1e-6), 0, 1)
    env = np.convolve(env, np.ones(int(0.25 * SR)) / int(0.25 * SR), mode="same")
    music_gain = 0.20 * (1 - 0.65 * env)
    mix = voice_track * 1.0 + m * music_gain + build_sfx(sfx_events, total)[:N] * 0.5
    mix = np.tanh(mix * 1.15) / np.tanh(1.15)
    mix_wav = WORK / "mix.wav"
    wavfile.write(str(mix_wav), SR, (mix * 32767).astype(np.int16))
    voice_wav = WORK / "voice.wav"
    wavfile.write(str(voice_wav), SR, (np.clip(voice_track, -1, 1) * 32767).astype(np.int16))

    # 4. captions
    ass = WORK / "captions.ass"
    if not args.no_captions:
        log("[4/5] Captions (faster-whisper)")
        import pipeline as P
        words = P.transcribe_words(voice_wav)
        build_story_ass(words, ass)
    else:
        log("[4/5] Captions skipped")

    # 5. final encode
    log("[5/5] Final encode")
    out = ROOT / args.output
    out.parent.mkdir(parents=True, exist_ok=True)
    concat = WORK / "clips.txt"
    # paths relative to clips.txt: clip names are hex, so no quoting problems with apostrophes in ROOT
    concat.write_text("".join(f"file 'clips/{Path(j['out']).name}'\n" for j in jobs), encoding="utf-8")
    vf = [f"subtitles={ass.relative_to(ROOT).as_posix()}"] if not args.no_captions else []
    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(concat), "-i", str(mix_wav)]
    if vf:
        cmd += ["-vf", ",".join(vf)]
    cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(fps),
            "-c:a", "aac", "-b:a", "192k", "-shortest", "-movflags", "+faststart", str(out)]
    res = subprocess.run(cmd, cwd=str(ROOT), capture_output=True, text=True)
    if res.returncode:
        log(f"ERROR: final encode failed:\n{res.stderr[-800:]}")
        return 1

    if not args.limit:      # drop scene clips left over from earlier renders (~1 GB per full render)
        keep = {Path(j["out"]).name for j in jobs}
        for old in (WORK / "clips").glob("*.mp4"):
            if old.name not in keep:
                old.unlink(missing_ok=True)

    thumb = out.with_name("story_thumbnail.png")
    make_thumbnail(story, jobs, thumb, args.look)
    def show(path: Path) -> str:     # --output may point outside the repo
        return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)
    log(f"Rendered: {show(out)}  ({total / 60:.1f} min)  thumbnail: {show(thumb)}")

    if args.upload:
        try:
            import pipeline as P
            P.step_upload(out, story, "long")
        except Exception as exc:  # noqa: BLE001
            log(f"UPLOAD FAILED (video is still at {out}): {exc}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
