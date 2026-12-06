#!/usr/bin/env python3
"""Procedural "ball simulator" Short (1080x1920, 30 fps) - no stock footage, no voiceover.

Gimmick: ONE ball bounces inside a neon ring. Every wall hit spawns another ball, so the count
explodes (1 -> cap). Every bounce plays a pentatonic note, so the physics composes its own tune,
over procedural background music. The last seconds pull every ball back into the starting ball,
so the final frame matches the first and the Short loops cleanly.

    python ball_sim.py                         # -> output/ball_short.mp4 (~30 s)
    python ball_sim.py --seed 3 --cap 150
    python ball_sim.py --upload                # private upload, same auth as pipeline.py
"""
from __future__ import annotations

import argparse
import colorsys
import math
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent

W, H, FPS = 1080, 1920, 30
SUB = 4                          # physics substeps per frame
DT = 1.0 / (FPS * SUB)
CX, CY, R = 540, 1080, 420       # arena circle (inner edge)
BALL_R = 24
GRAVITY = 900.0
HW, HH = W // 2, H // 2          # half-res buffer for glow/trails
TRAIL_DECAY = 0.82
SR = 44100

FONT_CANDIDATES = [
    "C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/impact.ttf",
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]


def font(size: int) -> ImageFont.FreeTypeFont:
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default(size)


# --------------------------------------------------------------------------- #
# Physics
# --------------------------------------------------------------------------- #
class Sim:
    def __init__(self, seed: int, cap: int, spawn_cd: float):
        self.rng = np.random.default_rng(seed)
        self.cap, self.spawn_cd = cap, spawn_cd
        self.pos = np.zeros((cap, 2))
        self.vel = np.zeros((cap, 2))
        self.cd = np.zeros(cap)
        self.hue = np.zeros(cap)
        self.hits = np.zeros(cap, dtype=int)
        self.n = 1
        self.pos[0] = (CX - 140, CY - 170)
        self.vel[0] = (520, -260)
        self.cd[0] = 0.0
        self.events: list[tuple[float, int, float, int, int]] = []   # (t, ball, x, hit_no, n_balls)
        self._tri: dict[int, tuple] = {}

    def _spawn(self, parent: int, nrm: np.ndarray) -> None:
        k = self.n
        self.pos[k] = self.pos[parent] - nrm * (2 * BALL_R + 3)
        speed = float(np.clip(np.hypot(*self.vel[parent]), 350, 800))
        ang = math.atan2(-nrm[1], -nrm[0]) + self.rng.uniform(-0.9, 0.9)
        self.vel[k] = (speed * math.cos(ang), speed * math.sin(ang))
        self.cd[k] = self.spawn_cd * self.rng.uniform(0.5, 1.0)
        self.hue[k] = (k * 0.61803398875) % 1.0
        self.n += 1

    def _ball_collisions(self) -> None:
        n = self.n
        if n < 2:
            return
        p, v = self.pos[:n], self.vel[:n]
        if n not in self._tri:
            self._tri[n] = np.triu_indices(n, 1)
        iu = self._tri[n]
        d = p[iu[0]] - p[iu[1]]
        dist2 = np.einsum("ij,ij->i", d, d)
        hit = np.nonzero(dist2 < (2 * BALL_R) ** 2)[0]
        for h in hit:
            i, j = iu[0][h], iu[1][h]
            dv = p[i] - p[j]
            dist = math.hypot(dv[0], dv[1]) or 1e-6
            nrm = dv / dist
            push = (2 * BALL_R - dist) / 2
            p[i] += nrm * push
            p[j] -= nrm * push
            rel = float((v[i] - v[j]) @ nrm)
            if rel < 0:                      # approaching: equal-mass elastic exchange
                v[i] -= rel * nrm
                v[j] += rel * nrm

    def step(self, t: float) -> int:
        """Advance one substep; return the number of wall hits."""
        n = self.n
        p, v = self.pos, self.vel
        v[:n, 1] += GRAVITY * DT
        p[:n] += v[:n] * DT
        self.cd[:n] = np.maximum(0.0, self.cd[:n] - DT)
        self._ball_collisions()

        d = p[:n] - (CX, CY)
        dist = np.hypot(d[:, 0], d[:, 1])
        walls = 0
        for i in np.nonzero(dist + BALL_R > R)[0]:
            nrm = d[i] / (dist[i] or 1e-6)
            vn = float(v[i] @ nrm)
            if vn > 0:
                v[i] -= 2 * vn * nrm
            p[i] = (CX, CY) + nrm * (R - BALL_R)
            self.hits[i] += 1
            walls += 1
            self.events.append((t, int(i), float(p[i, 0]), int(self.hits[i]), self.n))
            if self.cd[i] <= 0 and self.n < self.cap:
                self.cd[i] = self.spawn_cd
                self._spawn(int(i), nrm)
        return walls


def smoothstep(u: float) -> float:
    u = min(1.0, max(0.0, u))
    return u * u * (3 - 2 * u)


def simulate(duration: float, collapse_len: float, seed: int, cap: int, spawn_cd: float):
    """Return per-frame render data, the audio events, and the frame where the collapse starts."""
    total = int(round(duration * FPS))
    cf = total - int(round(collapse_len * FPS))
    sim = Sim(seed, cap, spawn_cd)
    p0 = sim.pos[0].copy()
    frames: list[dict] = []
    t = 0.0
    last = None
    for f in range(total):
        if f < cf:
            walls = 0
            for _ in range(SUB):
                walls += sim.step(t)
                t += DT
            n = sim.n
            last = (sim.pos[:n].copy(), sim.hue[:n].copy())
            frames.append({"pos": last[0], "hue": last[1], "rad": np.full(n, float(BALL_R)),
                           "label": n, "walls": walls})
        else:
            u = (f - cf) / max(1, total - 1 - cf)
            e = smoothstep(u)
            pos0, hue = last
            n = len(pos0)
            pos = pos0 + (p0 - pos0) * e
            rad = np.full(n, BALL_R * (1 - e) ** 0.8)
            rad[0] = BALL_R
            frames.append({"pos": pos, "hue": hue, "rad": rad,
                           "label": max(1, int(round(1 + (n - 1) * (1 - e)))), "walls": 0})
    return frames, sim.events, cf


# --------------------------------------------------------------------------- #
# Audio
# --------------------------------------------------------------------------- #
SCALE = (0, 2, 4, 7, 9)          # C major pentatonic: any sequence of notes sounds consonant


def pluck(freq: float) -> np.ndarray:
    t = np.arange(int(0.5 * SR)) / SR
    w = np.sin(2 * np.pi * freq * t) + 0.35 * np.sin(2 * np.pi * 2 * freq * t) * np.exp(-t * 9)
    w *= np.exp(-t * 7.5)
    w[:90] *= np.linspace(0, 1, 90)
    return w.astype(np.float32)


def build_audio(events, duration: float, cf: int, music_mood: str, out_wav: Path) -> None:
    from scipy.io import wavfile

    import music_gen

    N = int(duration * SR)
    sfx = np.zeros((2, N + SR), dtype=np.float32)
    cache: dict[int, np.ndarray] = {}
    for t, ball, x, hit_no, n_balls in events:
        idx = (ball * 2 + hit_no) % 15
        midi = 60 + 12 * (idx // 5) + SCALE[idx % 5]
        if midi not in cache:
            cache[midi] = pluck(440.0 * 2 ** ((midi - 69) / 12))
        w = cache[midi]
        s = int(t * SR)
        gain = 0.42 / (1 + n_balls / 30.0) ** 0.5            # keep the crescendo from clipping
        pan = min(1.0, max(-1.0, (x - CX) / R)) * 0.5 + 0.5
        sfx[0, s:s + len(w)] += w * gain * math.cos(pan * math.pi / 2)
        sfx[1, s:s + len(w)] += w * gain * math.sin(pan * math.pi / 2)

    # collapse: rising "vacuum" sweep, then a soft pop on the last ball
    c0 = int((cf / FPS) * SR)
    L = N - c0
    if L > 0:
        tt = np.arange(L) / SR
        freq = 140 * (1800 / 140) ** (tt / (L / SR))
        sweep = np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.linspace(0, 0.22, L) ** 1.3
        sfx[:, c0:c0 + L] += sweep.astype(np.float32)
        pop = pluck(1318.5) * 0.5
        s = max(0, N - int(0.12 * SR))
        seg = pop[: N + SR - s]
        sfx[:, s:s + len(seg)] += seg

    with tempfile.TemporaryDirectory() as tmp:
        mpath = Path(tmp) / "music.wav"
        music_gen.generate(music_mood, duration, mpath)
        sr, m = wavfile.read(str(mpath))
        m = (m.astype(np.float32) / 32768.0).T
    mix = sfx[:, :N].copy()
    mix[:, : m.shape[1]] += m[:, :N] * 0.35
    peak = float(np.abs(mix).max()) or 1.0
    mix *= min(1.0, 0.92 / peak) if peak > 0.92 else 1.0
    wavfile.write(str(out_wav), SR, (mix.T * 32767).astype(np.int16))


# --------------------------------------------------------------------------- #
# Rendering
# --------------------------------------------------------------------------- #
def hsv(h: float, s: float = 0.9, v: float = 1.0) -> tuple[int, int, int]:
    r, g, b = colorsys.hsv_to_rgb(h % 1.0, s, v)
    return int(r * 255), int(g * 255), int(b * 255)


def make_background() -> Image.Image:
    y = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    x = np.linspace(-1, 1, W, dtype=np.float32)[None, :]
    vig = 1.0 - 0.45 * (x ** 2)
    top, bot = np.array([10, 6, 30], np.float32), np.array([2, 2, 12], np.float32)
    img = (top[None, None, :] * (1 - y[..., None]) + bot[None, None, :] * y[..., None]) * vig[..., None]
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8), "RGB")


def make_ring() -> Image.Image:
    ring = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(ring)
    d.ellipse([CX - R - 8, CY - R - 8, CX + R + 8, CY + R + 8], outline=(0, 225, 255), width=8)
    glow = ring.filter(ImageFilter.GaussianBlur(18))
    return ImageChops.add(ImageChops.add(ring, glow), ImageChops.add(glow, glow))


def render(frames, audio_wav: Path, out_path: Path, duration: float) -> None:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    bg, ring = make_background(), make_ring()
    f_title, f_count, f_label, f_small = font(112), font(180), font(54), font(50)
    trail = np.zeros((HH, HW, 3), np.float32)
    flash = 0.0

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", str(audio_wav), "-t", f"{duration:.3f}",
           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-r", str(FPS),
           "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(out_path)]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        for fi, fr in enumerate(frames):
            t = fi / FPS
            flash = min(1.0, flash * 0.86 + 0.06 * fr["walls"])
            lut = [min(255, int(i * (0.55 + 0.6 * flash))) for i in range(256)]

            # glow + trails on a half-res buffer
            layer = Image.new("RGB", (HW, HH))
            ld = ImageDraw.Draw(layer)
            for (x, y), h, r in zip(fr["pos"], fr["hue"], fr["rad"]):
                if r < 1:
                    continue
                c = hsv(h)
                ld.ellipse([x / 2 - r / 2 * 1.15, y / 2 - r / 2 * 1.15, x / 2 + r / 2 * 1.15, y / 2 + r / 2 * 1.15],
                           fill=c)
            trail = np.maximum(trail * TRAIL_DECAY, np.asarray(layer, dtype=np.float32))
            t8 = Image.fromarray(trail.astype(np.uint8), "RGB")
            # dim glow/trails as the arena fills so 100+ balls stay colourful instead of blowing out to white
            gg = max(0.3, 1.0 - len(fr["pos"]) / 150.0)
            glut = [int(i * gg) for i in range(256)] * 3
            glow = t8.filter(ImageFilter.GaussianBlur(7)).resize((W, H), Image.BILINEAR).point(glut)
            sharp = t8.resize((W, H), Image.BILINEAR).point(glut)

            img = ImageChops.add(bg, ring.point(lut * 3))
            img = ImageChops.add(ImageChops.add(img, glow), ImageChops.add(glow, sharp))
            d = ImageDraw.Draw(img)
            for (x, y), h, r in zip(fr["pos"], fr["hue"], fr["rad"]):
                if r >= 1:
                    d.ellipse([x - r, y - r, x + r, y + r], fill=hsv(h, 0.35))

            # text: hook + live counter
            for text, y in (("EVERY BOUNCE", 215), ("= +1 BALL", 335)):
                d.text((W / 2, y), text, font=f_title, anchor="mm", fill=(255, 255, 255),
                       stroke_width=7, stroke_fill=(0, 0, 0))
            d.text((W / 2, 495), str(fr["label"]), font=f_count, anchor="mm", fill=hsv(t * 0.12, 0.75),
                   stroke_width=8, stroke_fill=(0, 0, 0))
            d.text((W / 2, 610), "BALLS", font=f_label, anchor="mm", fill=(200, 200, 230),
                   stroke_width=4, stroke_fill=(0, 0, 0))
            d.text((W / 2, 1585), "WATCH TILL THE END", font=f_small, anchor="mm", fill=(255, 255, 255),
                   stroke_width=5, stroke_fill=(0, 0, 0))

            proc.stdin.write(img.tobytes())
            if fi % 150 == 0:
                print(f"[ball] frame {fi}/{len(frames)}  balls={fr['label']}", flush=True)
        proc.stdin.close()
        err = proc.stderr.read().decode(errors="replace")
        if proc.wait() != 0:
            raise RuntimeError(f"ffmpeg failed:\n{err[-600:]}")
    except BrokenPipeError:
        raise RuntimeError(f"ffmpeg closed early:\n{proc.stderr.read().decode(errors='replace')[-600:]}")


# --------------------------------------------------------------------------- #
METADATA = {
    "title": "This Ball Multiplies Every Time It Bounces",
    "description": ("One ball. Every bounce spawns another. How many can the ring hold?\n\n"
                    "#satisfying #ballsimulation #physics #asmr #loop"),
    "tags": ["ball simulation", "satisfying", "physics", "asmr", "oddly satisfying", "loop", "bouncing ball"],
}


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--duration", type=float, default=30.0)
    ap.add_argument("--collapse", type=float, default=4.0, help="seconds spent merging back into one ball (loop)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--cap", type=int, default=120, help="max number of balls")
    ap.add_argument("--spawn-cd", type=float, default=1.7, help="seconds before a ball can spawn again")
    ap.add_argument("--mood", default="energetic", choices=["calm", "mysterious", "energetic", "cinematic"])
    ap.add_argument("--output", default="output/ball_short.mp4")
    ap.add_argument("--dry-run", action="store_true", help="only print the ball-count timeline")
    ap.add_argument("--upload", action="store_true")
    args = ap.parse_args()

    print("[ball] simulating...", flush=True)
    frames, events, cf = simulate(args.duration, args.collapse, args.seed, args.cap, args.spawn_cd)
    timeline = ", ".join(f"{s}s:{frames[min(len(frames) - 1, s * FPS)]['label']}"
                         for s in range(0, int(args.duration), 3))
    first = events[0][0] if events else float("nan")
    print(f"[ball] first wall hit at {first:.2f}s | {len(events)} hits | count timeline -> {timeline}")
    if args.dry_run:
        return 0

    out = (ROOT / args.output) if not Path(args.output).is_absolute() else Path(args.output)
    with tempfile.TemporaryDirectory() as tmp:
        wav = Path(tmp) / "audio.wav"
        print("[ball] audio...", flush=True)
        build_audio(events, args.duration, cf, args.mood, wav)
        print("[ball] rendering...", flush=True)
        render(frames, wav, out, args.duration)
    print(f"Rendered: {out.relative_to(ROOT) if out.is_relative_to(ROOT) else out}")

    if args.upload:
        try:
            import pipeline
            pipeline.step_upload(out, METADATA, "short")
        except Exception as exc:  # noqa: BLE001 - the render is already safe on disk
            print(f"UPLOAD FAILED (video is still at {out}): {exc}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
