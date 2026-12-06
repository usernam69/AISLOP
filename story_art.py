"""Procedural 2D cartoon art for story_video.py: backdrops, characters, props, effects.

Everything is drawn with Pillow (no assets). Characters/props are drawn 2x supersampled for clean
edges and cached, so animation "on twos" (15 fps poses) is cheap.
"""
from __future__ import annotations

import colorsys
import json
import math
import random
from functools import lru_cache

import numpy as np
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageOps

from ball_sim import font  # bold TTF lookup shared with the ball simulator

W, H = 1920, 1080
GROUND_Y = 880
SS = 2
INK = (18, 16, 30)


def rgb(c):
    if isinstance(c, str):
        c = c.lstrip("#")
        if len(c) == 3:          # short hex, e.g. "#fa0"
            c = "".join(ch * 2 for ch in c)
        return tuple(int(c[i:i + 2], 16) for i in (0, 2, 4))
    return tuple(int(v) for v in c)


def mix(a, b, t):
    return tuple(int(a[i] * (1 - t) + b[i] * t) for i in range(3))


# --------------------------------------------------------------------------- #
# Backdrops
# --------------------------------------------------------------------------- #
PALETTES = {
    "day":    dict(top=(70, 150, 255), bot=(190, 230, 255), ground=(86, 160, 96), dark=0.0, lit=False),
    "dusk":   dict(top=(70, 40, 130), bot=(255, 150, 90), ground=(52, 44, 84), dark=0.35, lit=True),
    "night":  dict(top=(6, 8, 32), bot=(30, 40, 96), ground=(22, 26, 52), dark=0.6, lit=True),
    "red":    dict(top=(50, 0, 10), bot=(230, 60, 30), ground=(46, 12, 16), dark=0.45, lit=True),
    "purple": dict(top=(22, 4, 56), bot=(160, 70, 210), ground=(34, 16, 60), dark=0.5, lit=True),
    "void":   dict(top=(4, 4, 14), bot=(28, 20, 66), ground=(16, 12, 38), dark=0.7, lit=True),
}


def vgradient(top, bot, h=H, w=W) -> Image.Image:
    t = np.linspace(0, 1, h, dtype=np.float32)[:, None, None]
    arr = np.array(top, np.float32)[None, None, :] * (1 - t) + np.array(bot, np.float32)[None, None, :] * t
    return Image.fromarray(np.repeat(arr, w, axis=1).astype(np.uint8), "RGB")


def _glow_blob(img, xy, r, color, alpha=0.5, blur=None):
    layer = Image.new("RGB", img.size)
    ImageDraw.Draw(layer).ellipse([xy[0] - r, xy[1] - r, xy[0] + r, xy[1] + r], fill=tuple(int(c * alpha) for c in color))
    layer = layer.filter(ImageFilter.GaussianBlur(blur or r * 0.6))
    img.paste(ImageChops.add(img, layer), (0, 0))      # in place, so callers keep their image
    return img


def _stars(d, rng, n=160, ymax=700):
    for _ in range(n):
        x, y, r = rng.randint(0, W), rng.randint(0, ymax), rng.choice((1, 1, 2, 2, 3))
        c = rng.choice(((255, 255, 255), (200, 220, 255), (255, 240, 200)))
        d.ellipse([x - r, y - r, x + r, y + r], fill=c)


def _ground(img, pal, strip=True):
    d = ImageDraw.Draw(img)
    g = pal["ground"]
    d.rectangle([0, GROUND_Y, W, H], fill=g)
    if strip:
        d.rectangle([0, GROUND_Y, W, GROUND_Y + 10], fill=mix(g, (255, 255, 255), 0.18))
    # soft darker band toward the bottom
    shade = vgradient(g, mix(g, (0, 0, 0), 0.5), H - GROUND_Y - 10)
    img.paste(shade, (0, GROUND_Y + 10))


def bg_city(img, pal, rng, damaged=False):
    d = ImageDraw.Draw(img)
    horizon = mix(pal["bot"], pal["top"], 0.2)
    for layer, (shade, hmin, hmax, wmin, wmax) in enumerate(((0.35, 260, 520, 90, 170), (0.55, 200, 460, 110, 200), (0.8, 140, 380, 130, 230))):
        x = -30
        col = mix(horizon, (10, 12, 26), shade)
        while x < W:
            w, h = rng.randint(wmin, wmax), rng.randint(hmin, hmax)
            d.rectangle([x, GROUND_Y - h, x + w, GROUND_Y + 4], fill=col)
            if layer == 2:
                for wy in range(GROUND_Y - h + 20, GROUND_Y - 20, 36):
                    for wx in range(x + 14, x + w - 18, 30):
                        on = pal["lit"] and rng.random() < 0.5
                        d.rectangle([wx, wy, wx + 14, wy + 20], fill=(255, 224, 120) if on else mix(col, (0, 0, 0), 0.25))
            if damaged and rng.random() < 0.5:
                d.polygon([(x, GROUND_Y - h), (x + w * 0.5, GROUND_Y - h - rng.randint(20, 60)), (x + w, GROUND_Y - h + 30)], fill=pal["bot"])
            x += w + rng.randint(2, 14)
    _ground(img, pal)
    d = ImageDraw.Draw(img)
    for x in range(0, W, 220):
        d.rectangle([x, GROUND_Y + 80, x + 110, GROUND_Y + 92], fill=mix(pal["ground"], (255, 255, 255), 0.5))
    if damaged:
        for _ in range(5):
            img = _glow_blob(img, (rng.randint(100, W - 100), GROUND_Y - rng.randint(0, 120)), rng.randint(90, 170), (255, 110, 30), 0.7)


def bg_room(img, pal, rng):
    d = ImageDraw.Draw(img)
    wall = mix((120, 130, 175), (20, 22, 45), pal["dark"])
    d.rectangle([0, 0, W, GROUND_Y], fill=wall)
    d.rectangle([0, GROUND_Y - 30, W, GROUND_Y], fill=mix(wall, (0, 0, 0), 0.25))   # baseboard
    # window with the outside sky
    win = vgradient(pal["top"], pal["bot"], 380, 300)
    img.paste(win, (1300, 170))
    d.rectangle([1300, 170, 1600, 550], outline=(236, 236, 246), width=14)
    d.line([1450, 170, 1450, 550], fill=(236, 236, 246), width=10)
    d.line([1300, 360, 1600, 360], fill=(236, 236, 246), width=10)
    if pal["lit"]:
        _stars(d, random.Random(3), 14, 1)
        d.ellipse([1500, 220, 1550, 270], fill=(250, 250, 220))
    _ground(img, dict(pal, ground=mix((150, 110, 80), (20, 14, 20), pal["dark"])), strip=False)
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([140, 640, 620, GROUND_Y - 6], 24, fill=mix((70, 110, 200), (10, 16, 40), pal["dark"]))   # bed
    d.rounded_rectangle([140, 600, 260, 700], 20, fill=mix((240, 240, 250), (30, 30, 50), pal["dark"]))
    d.rectangle([760, 700, 1160, 720], fill=mix((120, 80, 50), (10, 8, 14), pal["dark"]))   # desk
    d.rectangle([780, 720, 800, GROUND_Y], fill=mix((120, 80, 50), (10, 8, 14), pal["dark"]))
    d.rectangle([1120, 720, 1140, GROUND_Y], fill=mix((120, 80, 50), (10, 8, 14), pal["dark"]))
    d.rectangle([880, 560, 1040, 690], fill=(30, 34, 50), outline=(90, 94, 120), width=6)   # monitor
    d.rectangle([892, 572, 1028, 678], fill=(70, 150, 255) if not pal["dark"] > 0.5 else (90, 200, 255))
    for i in range(3):
        d.rectangle([260 + i * 150, 220, 380 + i * 150, 380], fill=mix((240, 200, 90), (40, 30, 60), pal["dark"]), outline=INK, width=5)


def bg_classroom(img, pal, rng):
    d = ImageDraw.Draw(img)
    wall = mix((236, 226, 190), (30, 28, 50), pal["dark"])
    d.rectangle([0, 0, W, GROUND_Y], fill=wall)
    d.rectangle([380, 150, 1540, 560], fill=(36, 84, 66), outline=(150, 110, 70), width=16)
    for _ in range(14):
        x, y = rng.randint(420, 1400), rng.randint(190, 520)
        d.line([x, y, x + rng.randint(30, 140), y + rng.randint(-14, 14)], fill=(235, 240, 235), width=4)
    _ground(img, dict(pal, ground=mix((200, 160, 110), (22, 18, 28), pal["dark"])), strip=False)
    d = ImageDraw.Draw(img)
    for row, (y, s) in enumerate(((GROUND_Y + 10, 1.0), (GROUND_Y + 80, 1.3))):
        for x in range(120 + row * 100, W, 380):
            w = int(220 * s)
            d.rectangle([x, y - int(70 * s), x + w, y - int(52 * s)], fill=mix((150, 100, 60), (20, 14, 20), pal["dark"]), outline=INK, width=4)
            d.rectangle([x + 12, y - int(52 * s), x + 22, y + 30], fill=INK)
            d.rectangle([x + w - 22, y - int(52 * s), x + w - 12, y + 30], fill=INK)


def bg_space(img, pal, rng):
    d = ImageDraw.Draw(img)
    _stars(d, rng, 260, H)
    for c, (x, y, r) in ((( 150, 60, 220), (300, 300, 340)), ((40, 120, 230), (1500, 700, 380)), ((230, 80, 160), (1000, 200, 260))):
        img = _glow_blob(img, (x, y), r, c, 0.42)
    d = ImageDraw.Draw(img)
    px, py, pr = 1450, 300, 130
    d.ellipse([px - pr, py - pr, px + pr, py + pr], fill=(210, 130, 80), outline=INK, width=6)
    d.ellipse([px - pr * 2, py - 24, px + pr * 2, py + 24], outline=(240, 210, 170), width=10)
    d.ellipse([px - pr + 20, py - pr + 20, px - 10, py - 10], fill=(235, 160, 110))
    d.polygon([(0, GROUND_Y + 40), (W, GROUND_Y + 40), (W - 160, H), (160, H)], fill=(36, 34, 64))   # floating platform
    d.line([(0, GROUND_Y + 40), (W, GROUND_Y + 40)], fill=(140, 130, 220), width=6)


def bg_desert(img, pal, rng):
    d = ImageDraw.Draw(img)
    img.paste(vgradient((255, 170, 90) if pal["dark"] < 0.5 else pal["top"], (255, 235, 170) if pal["dark"] < 0.5 else pal["bot"], GROUND_Y), (0, 0))
    d.ellipse([1360, 170, 1560, 370], fill=(255, 250, 220))
    for i, (base, col) in enumerate(((GROUND_Y - 120, (232, 170, 96)), (GROUND_Y - 40, (214, 148, 80)))):
        pts = [(0, H)] + [(x, base + math.sin(x / 260 + i * 2) * 50 + math.sin(x / 90) * 12) for x in range(0, W + 40, 40)] + [(W, H)]
        d.polygon(pts, fill=mix(col, (30, 20, 20), pal["dark"]))
    _ground(img, dict(pal, ground=mix((205, 140, 76), (30, 20, 20), pal["dark"])))


def bg_forest(img, pal, rng):
    d = ImageDraw.Draw(img)
    for layer, (shade, ys) in enumerate(((0.3, GROUND_Y - 260), (0.55, GROUND_Y - 120))):
        for x in range(-40, W + 80, 150 - layer * 30):
            h = rng.randint(260, 420) - layer * 40
            col = mix((46, 120, 70), (6, 20, 14), shade + pal["dark"] * 0.4)
            d.rectangle([x + 55, GROUND_Y - 120 - 40, x + 80, GROUND_Y], fill=mix((90, 60, 40), (8, 8, 10), pal["dark"]))
            d.polygon([(x - 30, GROUND_Y - 100), (x + 68, GROUND_Y - h), (x + 170, GROUND_Y - 100)], fill=col)
    _ground(img, dict(pal, ground=mix((70, 150, 80), (10, 22, 16), pal["dark"])))


def bg_lab(img, pal, rng):
    d = ImageDraw.Draw(img)
    wall = mix((200, 214, 232), (18, 24, 44), pal["dark"])
    d.rectangle([0, 0, W, GROUND_Y], fill=wall)
    for x in range(0, W, 240):
        d.line([x, 0, x, GROUND_Y], fill=mix(wall, (0, 0, 0), 0.2), width=4)
    for i, x in enumerate(range(160, W - 200, 420)):
        d.rounded_rectangle([x, 420, x + 280, GROUND_Y - 20], 18, fill=(60, 70, 96), outline=INK, width=6)
        d.rectangle([x + 24, 450, x + 256, 600], fill=(20, 40, 60))
        for k in range(5):
            d.ellipse([x + 30 + k * 46, 640, x + 52 + k * 46, 662], fill=rng.choice(((60, 255, 140), (255, 90, 90), (90, 180, 255))))
        d.rounded_rectangle([x + 100, 190, x + 180, 420], 36, fill=(120, 230, 255), outline=INK, width=5)   # tube
    _ground(img, dict(pal, ground=mix((150, 160, 180), (14, 16, 30), pal["dark"])))


def bg_ocean(img, pal, rng):
    d = ImageDraw.Draw(img)
    sea = vgradient(mix(pal["bot"], (20, 80, 150), 0.6), (10, 40, 100), H - 560)
    d.ellipse([1300, 300, 1500, 500], fill=(255, 245, 210) if pal["dark"] < 0.5 else (240, 240, 255))
    img.paste(sea, (0, 560))
    for y in range(580, H, 38):
        for x in range(-40 + (y % 76), W, 120):
            d.arc([x, y, x + 100, y + 30], 200, 340, fill=(255, 255, 255), width=4)
    d.rectangle([0, GROUND_Y, W, H], fill=mix((140, 96, 60), (14, 10, 12), pal["dark"]))
    for x in range(0, W, 130):
        d.line([x, GROUND_Y, x, H], fill=mix((90, 60, 36), (0, 0, 0), pal["dark"]), width=6)


def bg_sky(img, pal, rng):
    img.paste(vgradient((60, 130, 255), (210, 240, 255), GROUND_Y), (0, 0))
    d = ImageDraw.Draw(img)
    for _ in range(14):
        x, y = rng.randint(-100, W), rng.randint(60, 700)
        for k in range(5):
            r = rng.randint(50, 100)
            d.ellipse([x + k * 60 - r, y - r // 2, x + k * 60 + r, y + r // 2], fill=(255, 255, 255))
    d.ellipse([-200, GROUND_Y, W + 200, H + 400], fill=(250, 252, 255))


def bg_void(img, pal, rng):
    img.paste(vgradient((3, 3, 12), (30, 20, 70)), (0, 0))
    d = ImageDraw.Draw(img)
    _stars(d, rng, 90, GROUND_Y)
    vp = (W // 2, GROUND_Y - 160)
    for i in range(-16, 17):
        d.line([vp, (W // 2 + i * 260, H)], fill=(110, 80, 255), width=2)
    for k in range(1, 9):
        y = GROUND_Y - 160 + (k / 8) ** 2 * (H - GROUND_Y + 160)
        d.line([0, y, W, y], fill=(110, 80, 255), width=2)


def bg_arena(img, pal, rng):
    img.paste(vgradient((8, 6, 20), (40, 24, 60)), (0, 0))
    d = ImageDraw.Draw(img)
    for x in (300, 960, 1620):
        d.polygon([(x, 0), (x - 330, GROUND_Y), (x + 330, GROUND_Y)], fill=(48, 44, 72))
    for i in range(12):
        d.rectangle([i * 170, 120 + (i % 3) * 40, i * 170 + 90, 330], fill=(24, 18, 44))
    d.ellipse([-300, GROUND_Y - 120, W + 300, H + 300], fill=(54, 40, 86), outline=(255, 220, 120), width=8)


SETS = {"city": bg_city, "room": bg_room, "classroom": bg_classroom, "space": bg_space, "desert": bg_desert,
        "forest": bg_forest, "lab": bg_lab, "ocean": bg_ocean, "sky": bg_sky, "void": bg_void, "arena": bg_arena}


@lru_cache(maxsize=4)
def make_background(set_name: str, time: str, seed: int = 1) -> Image.Image:
    pal = PALETTES.get(time, PALETTES["day"])
    img = vgradient(pal["top"], pal["bot"])
    rng = random.Random(seed * 131 + len(set_name))
    if set_name in ("city", "ruins"):
        bg_city(img, pal, rng, damaged=(set_name == "ruins" or time == "red"))
    else:
        SETS.get(set_name, bg_city)(img, pal, rng)
    if pal["dark"] > 0:      # global mood tint
        img = ImageChops.blend(img, Image.new("RGB", img.size, mix(pal["top"], (0, 0, 0), 0.5)), pal["dark"] * 0.15)
    return img


# Horizon (screen row where the ground plane starts) per set: rows above it are the "far" layer that
# moves slower than the characters (parallax), rows below move with them so feet stay planted.
HORIZON = {"void": GROUND_Y - 160, "arena": GROUND_Y - 120, "ocean": 560, "space": GROUND_Y + 40}
FAR_PAD = 160          # sky rows added above/below the far layer so parallax never runs off the image


@lru_cache(maxsize=4)
def far_layer(set_name: str, time: str, seed: int = 1) -> Image.Image:
    """The backdrop, softly blurred (shallow depth of field) and padded by FAR_PAD rows top and bottom."""
    bg = make_background(set_name, time, seed).filter(ImageFilter.GaussianBlur(1.1))
    a = np.asarray(bg)
    top = np.repeat(a[:1].mean(axis=1, keepdims=True).astype(np.uint8), W, axis=1)
    a = np.concatenate([np.repeat(top, FAR_PAD, axis=0), a, np.repeat(a[-1:], FAR_PAD, axis=0)], axis=0)
    return Image.fromarray(a, "RGB")


# --------------------------------------------------------------------------- #
# Subtle 3D: soft "clay" volume for flat sprites
# --------------------------------------------------------------------------- #
_L = np.array([-0.5, -0.7, 0.55]); _L = _L / np.linalg.norm(_L)            # light from the upper left, front
_HV = _L + np.array([0.0, 0.0, 1.0]); _HV = _HV / np.linalg.norm(_HV)     # Blinn half vector (viewer at +z)


def shade_3d(img: Image.Image, radius: float = 13, strength: float = 0.45, gloss: float = 0.2,
             shadow: tuple = (10, 8, 0.22)) -> Image.Image:
    """Give a flat RGBA sprite a light, rounded look without changing its outline.

    A height map is built from the blurred silhouette (two scales: big shapes + thin limbs), turned into
    normals and lit from the upper left (diffuse + a small highlight); a soft drop shadow lifts it off the
    backdrop. Blurs run at half resolution to keep it cheap.
    """
    w, h = img.size
    alpha = img.getchannel("A")
    small = alpha.resize((max(1, w // 2), max(1, h // 2)), Image.BILINEAR)
    r = radius / 2
    hmap = (np.asarray(small.filter(ImageFilter.GaussianBlur(r)), np.float32) * 0.6
            + np.asarray(small.filter(ImageFilter.GaussianBlur(r * 2.5)), np.float32) * 0.4) / 255.0
    gy, gx = np.gradient(hmap)
    k = radius * 1.6                     # slope scale: silhouette edges tilt ~45 degrees
    nx, ny = -gx * k, -gy * k
    inv = 1.0 / np.sqrt(nx * nx + ny * ny + 1.0)
    nx, ny, nz = nx * inv, ny * inv, inv
    diffuse = nx * _L[0] + ny * _L[1] + nz * _L[2]
    shade = 1.0 + strength * (diffuse - _L[2])            # 1.0 on flat areas
    spec = np.clip(nx * _HV[0] + ny * _HV[1] + nz * _HV[2], 0, 1) ** 28 * gloss
    up = lambda m, lo, hi: np.asarray(Image.fromarray(np.clip((m - lo) / (hi - lo) * 255, 0, 255).astype(np.uint8))
                                      .resize((w, h), Image.BILINEAR), np.float32) / 255 * (hi - lo) + lo
    shade, spec = up(shade, 0.4, 1.6), up(spec, 0.0, 1.0)
    a = np.asarray(img).astype(np.float32)
    a[..., :3] = np.clip(a[..., :3] * shade[..., None] + spec[..., None] * 255, 0, 255)
    lit = Image.fromarray(a.astype(np.uint8), "RGBA")
    if not shadow:
        return lit
    dx, dy, op = shadow
    sh = small.filter(ImageFilter.GaussianBlur(max(1.0, r * 0.7))).resize((w, h), Image.BILINEAR)
    sh_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    sh_layer.putalpha(sh.point(lambda v: int(v * op)))
    out = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    out.alpha_composite(sh_layer, (int(dx), int(dy)))
    out.alpha_composite(lit)
    return out


# --------------------------------------------------------------------------- #
# Characters (front view, chibi proportions)
# --------------------------------------------------------------------------- #
CW, CH = 600, 800
FEET = (300, 740)


def pose_params(pose: str, t: float) -> dict:
    s = math.sin
    p = dict(arm_r=(14, 8), arm_l=(14, 8), leg_r=(6, 0), leg_l=(6, 0), bob=0.0, tilt=0.0, dy=0.0)
    if pose == "idle":
        p.update(bob=s(t * 3) * 3, arm_r=(14 + s(t * 3) * 3, 8), arm_l=(14 - s(t * 3) * 3, 8))
    elif pose == "walk":
        ph = t * 8
        p.update(leg_r=(s(ph) * 32, max(0, -s(ph)) * 30), leg_l=(-s(ph) * 32, max(0, s(ph)) * 30),
                 arm_r=(-s(ph) * 30, 12), arm_l=(s(ph) * 30, 12), bob=abs(s(ph)) * 7)
    elif pose == "run":
        ph = t * 12
        p.update(leg_r=(s(ph) * 55, max(0, -s(ph)) * 70), leg_l=(-s(ph) * 55, max(0, s(ph)) * 70),
                 arm_r=(-s(ph) * 55, 70), arm_l=(s(ph) * 55, 70), bob=abs(s(ph)) * 12, tilt=8)
    elif pose == "jump":
        k = max(0.0, s(t * 4))
        p.update(dy=-k * 170, arm_r=(150, 165), arm_l=(150, 165), leg_r=(12, 40), leg_l=(12, 40))
    elif pose == "point":
        p.update(arm_r=(96, 96), arm_l=(10, 6), bob=s(t * 3) * 2)
    elif pose == "shock":
        j = s(t * 38) * 4
        p.update(arm_r=(150 + j, 160), arm_l=(150 - j, 160), bob=j, leg_r=(10, 0), leg_l=(10, 0))
    elif pose == "fall":
        p.update(tilt=s(t * 5) * 8 + 24, dy=-220, arm_r=(120, 140), arm_l=(120, 140), leg_r=(28, 50), leg_l=(10, 30))
    elif pose == "float":
        p.update(dy=-90 + s(t * 2) * 14, tilt=s(t * 1.5) * 3, arm_r=(32, 40), arm_l=(32, 40), leg_r=(8, -4), leg_l=(8, -4))
    elif pose == "flex":
        p.update(arm_r=(90, 178), arm_l=(90, 178), bob=s(t * 6) * 3, leg_r=(12, 0), leg_l=(12, 0))
    elif pose == "cheer":
        p.update(dy=-abs(s(t * 6)) * 40, arm_r=(155 + s(t * 10) * 12, 170), arm_l=(155 - s(t * 10) * 12, 170))
    elif pose == "sad":
        p.update(tilt=5, bob=s(t * 1.5) * 2, arm_r=(6, 4), arm_l=(6, 4))
    elif pose == "dance":
        p.update(tilt=s(t * 7) * 9, arm_r=(110 + s(t * 7) * 40, 150), arm_l=(110 - s(t * 7) * 40, 150),
                 leg_r=(10 + s(t * 7) * 14, 0), leg_l=(10 - s(t * 7) * 14, 0), bob=abs(s(t * 7)) * 8)
    elif pose == "punch":
        e = max(0.0, s(t * 9))
        p.update(arm_r=(14 + e * 78, 8 + e * 82), arm_l=(30, 100), tilt=e * 6)
    elif pose == "sit":
        p.update(leg_r=(86, 90), leg_l=(86, 90), arm_r=(20, 40), arm_l=(20, 40), dy=60, bob=s(t * 2))
    return p


def _limb(d, root, a1, a2, l1, l2, width, color, side):
    """Two-segment limb; angles are measured from straight down, + = outward (side = +1 right, -1 left)."""
    def step(p, a, l):
        r = math.radians(a)
        return (p[0] + side * math.sin(r) * l, p[1] + math.cos(r) * l)
    mid = step(root, a1, l1)
    end = step(mid, a2 if a2 > -999 else a1, l2)
    for w, col in ((width + 12, INK), (width, color)):
        d.line([root, mid, end], fill=col, width=int(w), joint="curve")
        for pt in (root, mid, end):
            d.ellipse([pt[0] - w / 2, pt[1] - w / 2, pt[0] + w / 2, pt[1] + w / 2], fill=col)
    return end


def _face(d, cx, cy, r, emo, mouth, ink=INK):
    ex, ey = r * 0.38, cy - r * 0.02
    def eye(x, y, sign):
        if emo == "happy":
            d.arc([x - 20, y - 12, x + 20, y + 20], 200, 340, fill=ink, width=7)
        elif emo == "smug":
            d.ellipse([x - 19, y - 8, x + 19, y + 18], fill=(255, 255, 255), outline=ink, width=4)
            d.ellipse([x - 8, y, x + 8, y + 15], fill=ink)
            d.rectangle([x - 22, y - 12, x + 22, y + 2], fill=(244, 200, 160))
            d.line([x - 22, y + 2, x + 22, y + 2], fill=ink, width=5)
        else:
            big = 1.35 if emo == "shocked" else 1.0
            d.ellipse([x - 19 * big, y - 24 * big, x + 19 * big, y + 24 * big], fill=(255, 255, 255), outline=ink, width=5)
            pr = 5 if emo == "shocked" else 9
            d.ellipse([x - pr, y - pr + 3, x + pr, y + pr + 3], fill=ink)
            d.ellipse([x - pr / 2.4, y - pr + 1, x + pr / 4, y - 1], fill=(255, 255, 255))
        if emo == "angry":
            d.line([x - sign * 26, y - 40, x + sign * 18, y - 22], fill=ink, width=8)
        elif emo == "sad":
            d.line([x - sign * 22, y - 22, x + sign * 22, y - 40], fill=ink, width=7)
        elif emo == "shocked":
            d.line([x - 22, y - 50, x + 22, y - 54], fill=ink, width=7)
        elif emo != "happy":
            d.line([x - 20, y - 36, x + 20, y - 36], fill=ink, width=6)
    eye(cx - ex, ey, 1)
    eye(cx + ex, ey, -1)
    my = cy + r * 0.42
    o = mouth * 9
    if emo == "shocked":
        d.ellipse([cx - 16, my - 6, cx + 16, my + 34 + o], fill=(70, 20, 30), outline=ink, width=5)
    elif emo == "happy":
        if mouth:
            d.chord([cx - 30, my - 14, cx + 30, my + 28 + o], 0, 180, fill=(80, 20, 34), outline=ink, width=5)
        else:
            d.arc([cx - 28, my - 14, cx + 28, my + 22], 20, 160, fill=ink, width=7)
    elif emo in ("sad",):
        d.arc([cx - 24, my + 4, cx + 24, my + 36], 200, 340, fill=ink, width=7) if not mouth else d.ellipse([cx - 14, my, cx + 14, my + 12 + o], fill=(70, 20, 30), outline=ink, width=4)
    elif emo == "angry":
        d.ellipse([cx - 22, my, cx + 22, my + 14 + o], fill=(70, 20, 30), outline=ink, width=5) if mouth else d.line([cx - 22, my + 8, cx + 22, my + 8], fill=ink, width=7)
    elif emo == "smug":
        if mouth:   # lopsided talking smirk (smug characters talk too)
            d.chord([cx - 8, my - 2, cx + 34, my + 16 + o], 0, 180, fill=(70, 20, 30), outline=ink, width=5)
        else:
            d.arc([cx - 6, my - 8, cx + 40, my + 22], 10, 150, fill=ink, width=7)
    else:
        if mouth:
            d.ellipse([cx - 18, my - 2, cx + 18, my + 10 + o * 1.4], fill=(70, 20, 30), outline=ink, width=5)
        else:
            d.line([cx - 16, my + 6, cx + 16, my + 6], fill=ink, width=6)


def _tint(img: Image.Image, mode: str, seed: int = 0) -> Image.Image:
    a = np.array(img).astype(np.float32)
    alpha = a[..., 3:4]
    lum = (a[..., 0] * 0.3 + a[..., 1] * 0.59 + a[..., 2] * 0.11)[..., None]
    if mode == "stone":
        out = lum * 0.78 + 30
        out = np.concatenate([out * 1.0, out * 1.0, out * 1.05], axis=2)
        rng = np.random.default_rng(seed)
        out *= (0.9 + rng.random(out.shape[:2])[..., None] * 0.2)
    elif mode == "steel":
        yy = np.linspace(0, 1, a.shape[0])[:, None, None]
        band = 0.75 + 0.45 * np.abs(np.sin(yy * 9))
        out = lum * band * 1.1 + 25
        out = np.concatenate([out * 0.88, out * 0.96, out * 1.12], axis=2)
    else:
        return img
    res = np.concatenate([np.clip(out, 0, 255), alpha], axis=2).astype(np.uint8)
    im = Image.fromarray(res, "RGBA")
    if mode == "stone":       # cracks
        d = ImageDraw.Draw(im)
        rng = random.Random(seed)
        for _ in range(4):
            x, y = rng.randint(180, 420), rng.randint(300, 600)
            pts = [(x, y)]
            for _k in range(5):
                x += rng.randint(-26, 26); y += rng.randint(14, 40)
                pts.append((x, y))
            d.line(pts, fill=(40, 40, 46, 255), width=3)
    return im


@lru_cache(maxsize=240)
def _character_sprite(spec_json: str, pose: str, emo: str, tq: int, mouth: int, fx: tuple) -> Image.Image:
    spec = json.loads(spec_json)
    t = tq / 15.0
    pp = pose_params(pose, t)
    skin, hair_c = rgb(spec.get("skin", "#f2c9a0")), rgb(spec.get("hair_color", "#222233"))
    shirt, pants = rgb(spec.get("shirt", "#3b82f6")), rgb(spec.get("pants", "#1f2937"))
    img = Image.new("RGBA", (CW * SS, CH * SS), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = lambda v: (v[0] * SS, v[1] * SS)

    class Sc:      # scaled drawing proxy
        def line(self, pts, fill, width, joint=None):
            d.line([s(p) for p in pts], fill=fill, width=int(width * SS), joint=joint)
        def ellipse(self, box, **kw):
            d.ellipse([v * SS for v in box], **{k: (v * SS if k == "width" else v) for k, v in kw.items()})
        def polygon(self, pts, **kw):
            d.polygon([s(p) for p in pts], **kw)
        def rectangle(self, box, **kw):
            d.rectangle([v * SS for v in box], **{k: (v * SS if k == "width" else v) for k, v in kw.items()})
        def arc(self, box, a0, a1, **kw):
            d.arc([v * SS for v in box], a0, a1, fill=kw["fill"], width=int(kw["width"] * SS))
        def chord(self, box, a0, a1, **kw):
            d.chord([v * SS for v in box], a0, a1, **{k: (v * SS if k == "width" else v) for k, v in kw.items()})
    g = Sc()

    fx0, fy0 = FEET
    tilt = math.radians(pp["tilt"])
    hip = (fx0, fy0 - 150 + pp["dy"] - pp["bob"])
    neck = (hip[0] + math.sin(tilt) * 150, hip[1] - math.cos(tilt) * 150)
    head = (neck[0] + math.sin(tilt) * 66, neck[1] - math.cos(tilt) * 66)
    hr = 90

    # cape behind
    if spec.get("accessory") == "cape":
        wob = math.sin(t * 5) * 18
        g.polygon([(neck[0] - 50, neck[1]), (neck[0] + 50, neck[1]), (neck[0] + 110 + wob, hip[1] + 150), (neck[0] - 110 + wob, hip[1] + 150)],
                  fill=rgb(spec.get("cape_color", "#d62839")), outline=INK)

    # legs (hip joints), arms (shoulders)
    for side, key in ((-1, "leg_l"), (1, "leg_r")):
        a1, a2 = pp[key]
        _limb(d, s((hip[0] + side * 24, hip[1] + 10)), a1, a2, 75 * SS, 75 * SS, 44 * SS, pants, side)
    # torso capsule
    for w, col in ((98 + 12, INK), (98, shirt)):
        d.line([s(hip), s(neck)], fill=col, width=w * SS)
        for pt in (hip, neck):
            d.ellipse([(pt[0] - w / 2) * SS, (pt[1] - w / 2) * SS, (pt[0] + w / 2) * SS, (pt[1] + w / 2) * SS], fill=col)
    if spec.get("emblem"):
        cx, cy = (hip[0] + neck[0]) / 2, (hip[1] + neck[1]) / 2
        g.polygon([(cx, cy - 26), (cx + 24, cy), (cx, cy + 26), (cx - 24, cy)], fill=rgb(spec["emblem"]), outline=INK)
    for side, key in ((-1, "arm_l"), (1, "arm_r")):
        a1, a2 = pp[key]
        end = _limb(d, s((neck[0] + side * 52, neck[1] + 18)), a1, a2, 66 * SS, 62 * SS, 32 * SS, skin, side)
        d.ellipse([end[0] - 20 * SS, end[1] - 20 * SS, end[0] + 20 * SS, end[1] + 20 * SS], fill=skin, outline=INK, width=4 * SS)
    # head
    style = spec.get("hair", "spiky")
    if style == "long":
        # back of the hair + two side strands to the shoulders; the gap between them keeps the chin and neck
        # clear (one big ellipse behind the head read as a beard)
        g.ellipse([head[0] - hr - 18, head[1] - hr - 16, head[0] + hr + 18, head[1] + hr * 0.45], fill=hair_c, outline=INK, width=5)
        for side in (-1, 1):
            xa, xb = head[0] + side * (hr + 22), head[0] + side * hr * 0.42
            g.ellipse([min(xa, xb), head[1] - hr * 0.55, max(xa, xb), head[1] + hr + 95], fill=hair_c, outline=INK, width=5)
    g.ellipse([head[0] - hr, head[1] - hr, head[0] + hr, head[1] + hr], fill=skin, outline=INK, width=6)
    if style == "spiky":
        _spiky_s(d, head, hr, hair_c)
    elif style in ("bob", "long"):
        g.chord([head[0] - hr - 6, head[1] - hr - 10, head[0] + hr + 6, head[1] + hr * 0.5], 180, 360, fill=hair_c, outline=INK, width=5)
    elif style == "mohawk":
        g.polygon([(head[0] - 26, head[1] - hr + 8), (head[0] - 10, head[1] - hr - 70), (head[0] + 6, head[1] - hr - 20), (head[0] + 26, head[1] - hr - 74), (head[0] + 36, head[1] - hr + 8)], fill=hair_c, outline=INK)
    elif style == "cap":
        g.chord([head[0] - hr - 4, head[1] - hr - 10, head[0] + hr + 4, head[1] + hr * 0.3], 180, 360, fill=rgb(spec.get("cap_color", "#d62839")), outline=INK, width=5)
        g.polygon([(head[0] - 10, head[1] - 8), (head[0] + 120, head[1] - 4), (head[0] + 110, head[1] + 16), (head[0] - 10, head[1] + 12)], fill=rgb(spec.get("cap_color", "#d62839")), outline=INK)
    elif style == "bald":
        pass
    _face_s(img, head, hr, emo, mouth)
    if spec.get("accessory") == "glasses":
        g.ellipse([head[0] - 62, head[1] - 22, head[0] - 10, head[1] + 28], outline=INK, width=6)
        g.ellipse([head[0] + 10, head[1] - 22, head[0] + 62, head[1] + 28], outline=INK, width=6)
        g.line([(head[0] - 10, head[1]), (head[0] + 10, head[1])], fill=INK, width=6)
    if spec.get("accessory") == "crown":
        g.polygon([(head[0] - 52, head[1] - hr + 6), (head[0] - 52, head[1] - hr - 46), (head[0] - 26, head[1] - hr - 14), (head[0], head[1] - hr - 56),
                   (head[0] + 26, head[1] - hr - 14), (head[0] + 52, head[1] - hr - 46), (head[0] + 52, head[1] - hr + 6)], fill=(255, 205, 40), outline=INK)
    img = img.resize((CW, CH), Image.LANCZOS)
    for f in fx:
        if f in ("stone", "steel"):
            img = _tint(img, f, seed=len(spec_json))
        elif f == "ghost":
            a = img.getchannel("A").point(lambda v: int(v * 0.5))
            img.putalpha(a)
    return shade_3d(img)


def _spiky_s(d, head, hr, color):
    pts = []
    n = 7
    for i in range(n * 2 + 1):
        a = math.pi + math.pi * i / (n * 2)
        rr = hr + (62 if i % 2 else 6)
        pts.append(((head[0] + math.cos(a) * rr) * SS, (head[1] + math.sin(a) * rr * 0.95) * SS))
    pts += [((head[0] + hr * 0.85) * SS, (head[1] - 6) * SS), ((head[0] - hr * 0.85) * SS, (head[1] - 6) * SS)]
    d.polygon(pts, fill=color, outline=INK)


def _face_s(img, head, hr, emo, mouth):
    """Draw the face at 1x on a small layer, enlarge it, and composite it onto the SS canvas."""
    size = int(hr * 2.4)
    layer = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    _face(ImageDraw.Draw(layer), size / 2, size / 2, hr, emo, mouth)
    layer = layer.resize((size * SS, size * SS), Image.LANCZOS)
    img.alpha_composite(layer, (int((head[0] - size / 2) * SS), int((head[1] - size / 2) * SS)))


def character_sprite(spec: dict, pose: str, emo: str, t: float, mouth: int, fx=()) -> Image.Image:
    return _character_sprite(json.dumps(spec, sort_keys=True), pose, emo, int(t * 15), int(mouth), tuple(fx))


# --------------------------------------------------------------------------- #
# Props (300x300 sprites, supersampled)
# --------------------------------------------------------------------------- #
PS = 300


def _star_pts(cx, cy, ro, ri, n=5, rot=-math.pi / 2):
    return [(cx + math.cos(rot + i * math.pi / n) * (ro if i % 2 == 0 else ri),
             cy + math.sin(rot + i * math.pi / n) * (ro if i % 2 == 0 else ri)) for i in range(n * 2)]


@lru_cache(maxsize=96)
def prop_sprite(kind: str, aq: int = 0, color: str = "") -> Image.Image:
    """aq = animation phase quantised (0..23) for the few animated props."""
    k = SS
    img = Image.new("RGBA", (PS * k, PS * k), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c = PS * k // 2
    ink = INK
    col = rgb(color) if color else None
    sc = lambda pts: [(x * k, y * k) for x, y in pts]
    w = 7 * k
    if kind == "star":
        d.polygon(sc(_star_pts(150, 155, 130, 55)), fill=col or (255, 214, 48), outline=ink, width=w)
    elif kind == "bolt":
        d.polygon(sc([(170, 10), (60, 165), (130, 165), (100, 290), (240, 120), (165, 120)]), fill=col or (255, 235, 60), outline=ink, width=w)
    elif kind == "heart":
        d.polygon(sc([(150, 270), (28, 150), (28, 90), (80, 40), (150, 90), (220, 40), (272, 90), (272, 150)]), fill=col or (240, 50, 90), outline=ink, width=w)
    elif kind == "skull":
        d.ellipse([60 * k, 30 * k, 240 * k, 200 * k], fill=(240, 240, 232), outline=ink, width=w)
        d.rounded_rectangle([100 * k, 180 * k, 200 * k, 260 * k], 18 * k, fill=(240, 240, 232), outline=ink, width=w)
        for x in (112, 188):
            d.ellipse([(x - 28) * k, 100 * k, (x + 28) * k, 160 * k], fill=ink)
        d.polygon(sc([(150, 150), (136, 182), (164, 182)]), fill=ink)
    elif kind == "planet":
        d.ellipse([40 * k, 40 * k, 260 * k, 260 * k], fill=col or (90, 170, 255), outline=ink, width=w)
        d.ellipse([70 * k, 80 * k, 150 * k, 130 * k], fill=(140, 210, 255))
        d.ellipse([0, 120 * k, 300 * k, 190 * k], outline=(250, 220, 160), width=12 * k)
    elif kind == "clock":
        d.ellipse([20 * k, 20 * k, 280 * k, 280 * k], fill=(250, 250, 244), outline=ink, width=10 * k)
        for i in range(12):
            a = i * math.pi / 6
            d.line([(150 + math.sin(a) * 105) * k, (150 - math.cos(a) * 105) * k, (150 + math.sin(a) * 122) * k, (150 - math.cos(a) * 122) * k], fill=ink, width=6 * k)
        a = aq / 24 * 2 * math.pi
        d.line([150 * k, 150 * k, (150 + math.sin(a) * 100) * k, (150 - math.cos(a) * 100) * k], fill=(220, 40, 40), width=7 * k)
        d.line([150 * k, 150 * k, (150 + math.sin(a / 12) * 70) * k, (150 - math.cos(a / 12) * 70) * k], fill=ink, width=10 * k)
    elif kind == "brain":
        for (x, y, r) in ((110, 130, 70), (190, 130, 70), (150, 90, 66), (150, 175, 60)):
            d.ellipse([(x - r) * k, (y - r) * k, (x + r) * k, (y + r) * k], fill=col or (250, 150, 190), outline=ink, width=w)
        for (x, y, r) in ((110, 130, 62), (190, 130, 62), (150, 92, 58), (150, 175, 52)):
            d.ellipse([(x - r) * k, (y - r) * k, (x + r) * k, (y + r) * k], fill=col or (250, 150, 190))
        d.line(sc([(150, 40), (140, 100), (160, 150), (150, 230)]), fill=ink, width=5 * k)
        d.arc([80 * k, 90 * k, 140 * k, 150 * k], 180, 330, fill=ink, width=5 * k)
        d.arc([160 * k, 90 * k, 230 * k, 160 * k], 210, 360, fill=ink, width=5 * k)
    elif kind == "flame":
        sway = math.sin(aq / 24 * 2 * math.pi) * 14
        d.polygon(sc([(150, 10), (230 + sway, 120), (255, 200), (200, 285), (100, 285), (45, 200), (80 - sway, 110), (125, 140)]), fill=(255, 120, 20), outline=ink, width=w)
        d.polygon(sc([(150, 110), (205 + sway, 190), (180, 270), (120, 270), (95, 190)]), fill=(255, 220, 70))
    elif kind == "shield":
        d.polygon(sc([(150, 20), (265, 60), (255, 170), (150, 285), (45, 170), (35, 60)]), fill=col or (70, 130, 240), outline=ink, width=w)
        d.polygon(sc([(150, 55), (230, 85), (222, 165), (150, 245)]), fill=(120, 175, 255))
    elif kind == "crown":
        d.polygon(sc([(30, 240), (30, 80), (95, 150), (150, 40), (205, 150), (270, 80), (270, 240)]), fill=(255, 205, 40), outline=ink, width=w)
        for x in (90, 150, 210):
            d.ellipse([(x - 14) * k, 190 * k, (x + 14) * k, 218 * k], fill=(230, 50, 70), outline=ink, width=4 * k)
    elif kind == "blackhole":
        a = aq / 24 * 360
        for i, (r, wd, cc) in enumerate(((140, 14, (255, 160, 60)), (115, 12, (255, 90, 160)), (92, 10, (150, 90, 255)))):
            d.arc([(150 - r) * k, (150 - r * 0.5) * k, (150 + r) * k, (150 + r * 0.5) * k], a + i * 60, a + i * 60 + 250, fill=cc, width=wd * k)
        d.ellipse([88 * k, 88 * k, 212 * k, 212 * k], fill=(2, 2, 6), outline=(180, 140, 255), width=5 * k)
    elif kind == "explosion":
        d.polygon(sc(_star_pts(150, 150, 145, 78, 12)), fill=(255, 120, 30), outline=ink, width=w)
        d.polygon(sc(_star_pts(150, 150, 100, 52, 10, 0.2)), fill=(255, 210, 60))
        d.polygon(sc(_star_pts(150, 150, 55, 30, 8, 0.1)), fill=(255, 250, 220))
    elif kind in ("question", "exclaim"):
        f = font(250 * k)
        d.text((150 * k, 140 * k), "?" if kind == "question" else "!", font=f, anchor="mm", fill=col or (255, 230, 60), stroke_width=12 * k, stroke_fill=ink)
    elif kind == "sword":
        d.polygon(sc([(140, 10), (160, 10), (166, 190), (134, 190)]), fill=(210, 220, 235), outline=ink, width=w)
        d.rectangle([90 * k, 190 * k, 210 * k, 212 * k], fill=(230, 180, 40), outline=ink, width=5 * k)
        d.rectangle([140 * k, 212 * k, 160 * k, 270 * k], fill=(120, 70, 40), outline=ink, width=5 * k)
    elif kind == "rock":
        d.polygon(sc([(30, 240), (60, 110), (130, 50), (210, 70), (265, 160), (250, 245)]), fill=col or (128, 128, 140), outline=ink, width=w)
        d.line(sc([(120, 60), (130, 130), (110, 190)]), fill=ink, width=5 * k)
    elif kind == "orb":
        d.ellipse([40 * k, 40 * k, 260 * k, 260 * k], fill=col or (140, 90, 255), outline=ink, width=w)
        d.ellipse([75 * k, 70 * k, 135 * k, 120 * k], fill=(230, 215, 255))
    else:       # "coin" / unknown -> gold coin
        d.ellipse([30 * k, 30 * k, 270 * k, 270 * k], fill=(255, 205, 40), outline=ink, width=w)
        d.ellipse([70 * k, 70 * k, 230 * k, 230 * k], outline=(210, 150, 20), width=8 * k)
    return shade_3d(img.resize((PS, PS), Image.LANCZOS), radius=9, shadow=(7, 6, 0.2))


PROP_ANIM_FRAMES = {"clock", "flame", "blackhole"}


# --------------------------------------------------------------------------- #
# Overlays / effects
# --------------------------------------------------------------------------- #
@lru_cache(maxsize=1)
def vignette() -> Image.Image:
    y, x = np.ogrid[:H, :W]
    r = np.sqrt(((x - W / 2) / (W / 2)) ** 2 + ((y - H / 2) / (H / 2)) ** 2)
    a = np.clip((r - 0.55) / 0.9, 0, 1) ** 1.6 * 150
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    img.putalpha(Image.fromarray(a.astype(np.uint8), "L"))
    return img


@lru_cache(maxsize=16)
def aura(color: tuple, r: int = 330) -> Image.Image:
    y, x = np.ogrid[:2 * r, :2 * r]
    d = np.sqrt((x - r) ** 2 + (y - r) ** 2) / r
    a = np.clip(1 - d, 0, 1) ** 1.5 * 200
    img = Image.new("RGBA", (2 * r, 2 * r), color + (0,))
    img.putalpha(Image.fromarray(a.astype(np.uint8), "L"))
    return img


@lru_cache(maxsize=1)
def shadow_sprite() -> Image.Image:
    img = Image.new("RGBA", (320, 70), (0, 0, 0, 0))
    ImageDraw.Draw(img).ellipse([10, 10, 310, 60], fill=(0, 0, 0, 110))
    return img.filter(ImageFilter.GaussianBlur(8))


def speed_lines(frame_idx: int, color=(255, 255, 255)) -> Image.Image:
    rng = random.Random(frame_idx // 2)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx, cy = W / 2, H / 2
    for _ in range(46):
        a = rng.uniform(0, 2 * math.pi)
        r0, r1 = rng.uniform(560, 760), rng.uniform(1100, 1400)
        wd = rng.uniform(0.01, 0.03)
        d.polygon([(cx + math.cos(a) * r0, cy + math.sin(a) * r0), (cx + math.cos(a - wd) * r1, cy + math.sin(a - wd) * r1),
                   (cx + math.cos(a + wd) * r1, cy + math.sin(a + wd) * r1)], fill=color + (150,))
    return img


def particles(kind: str, t: float, seed: int = 1) -> Image.Image:
    rng = random.Random(seed)
    img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i in range(70):
        x0, y0, sp, r = rng.uniform(0, W), rng.uniform(0, H), rng.uniform(0.4, 1.4), rng.uniform(2, 6)
        ph = rng.uniform(0, 6.28)
        if kind == "embers":
            x, y = x0 + math.sin(t * 1.5 + ph) * 40, (y0 - t * 120 * sp) % H
            col = (255, rng.randint(110, 200), 40, 220)
        elif kind == "snow":
            x, y = x0 + math.sin(t + ph) * 30, (y0 + t * 90 * sp) % H
            col = (255, 255, 255, 220)
        elif kind == "sparkles":
            x, y = x0, y0
            tw = (math.sin(t * 5 * sp + ph) + 1) / 2
            r *= 0.5 + tw * 1.6
            col = (255, 240, 150, int(80 + 175 * tw))
        else:    # dust
            x, y = (x0 + t * 60 * sp) % W, y0 + math.sin(t + ph) * 20
            col = (255, 240, 220, 110)
        d.ellipse([x - r, y - r, x + r, y + r], fill=col)
    return img


def _fit_font(text: str, size: int, max_w: int):
    f = font(size)
    while size > 40 and f.getlength(text) > max_w:
        size -= 6
        f = font(size)
    return f, size


def title_card(text: str, t: float, style: str = "slam", color=(255, 226, 60), size: int = 170, y: int = 190) -> Image.Image | None:
    """Kinetic big-text popup, t = seconds since it appeared."""
    if t < 0:
        return None
    if style == "slam":
        k = 1 + max(0.0, 1 - t / 0.18) * 1.6
        shake = max(0.0, 1 - t / 0.5) * 14
    elif style == "pop":
        k = 0.2 + 0.9 * min(1, t / 0.16) + 0.12 * math.sin(min(1, t / 0.3) * math.pi) if t < 0.3 else 1.0
        shake = 0
    else:
        k, shake = 1.0, 0
    layer = _text_block(text, int(size * k), tuple(color))
    ox = int(round(random.Random(int(t * 60)).uniform(-shake, shake)))
    out = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    out.paste(layer, (ox, y - 210))       # plain copy onto a transparent canvas (negative x is fine)
    return out


EXTRUDE = (6, 1.6, 2.6)      # 3D text depth: steps, dx and dy per step (px at 1080p)


def extrude_text(d: ImageDraw.ImageDraw, xy, text: str, f, color, stroke: int, scale: float = 1.0) -> None:
    """Draw `text` with a short darker extrusion behind it (down-right, away from the upper-left light)."""
    steps, dx, dy = EXTRUDE
    side = mix(color, INK, 0.62)
    for i in range(steps, 0, -1):
        d.text((xy[0] + i * dx * scale, xy[1] + i * dy * scale), text, font=f, anchor="mm", fill=side,
               stroke_width=stroke, stroke_fill=INK)
    d.text(xy, text, font=f, anchor="mm", fill=color, stroke_width=stroke, stroke_fill=INK)


@lru_cache(maxsize=12)
def _text_block(text: str, size: int, color: tuple) -> Image.Image:
    f, _ = _fit_font(text, size, 1780)
    layer = Image.new("RGBA", (W, 420), (0, 0, 0, 0))
    extrude_text(ImageDraw.Draw(layer), (W / 2, 210), text, f, color, 14)
    return layer
