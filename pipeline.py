#!/usr/bin/env python3
"""Zero-cost YouTube automation pipeline (Shorts 9:16 and long-form 16:9).

    python pipeline.py --format short            # reads script.json, renders output/final_short.mp4
    python pipeline.py --format long --upload    # renders output/final_long.mp4 and uploads (private)

Steps:
  A  voiceover (edge-tts)            -> temp/voiceover.mp3
  B  procedural music (music_gen.py) -> temp/bg_music.wav
  C  stock footage (Pixabay API)     -> temp/scene_XX_<format>.mp4
  D  word-level captions (faster-whisper) -> temp/captions.ass
  E  render + mix (FFmpeg)           -> output/final_<format>.mp4
  F  optional YouTube upload (Data API v3)
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent
TEMP = ROOT / "temp"
OUTPUT = ROOT / "output"

FORMATS = {
    "short": {"w": 1080, "h": 1920, "rate": "+10%", "out": "final_short.mp4"},
    "long": {"w": 1920, "h": 1080, "rate": "+3%", "out": "final_long.mp4"},
}
FPS = 30
MUSIC_VOLUME = 0.12
VOICE_VOLUME = 1.0
PIXABAY_URL = "https://pixabay.com/api/videos/"
VALID_MOODS = ("calm", "mysterious", "energetic", "cinematic")


def log(msg: str) -> None:
    print(msg, flush=True)


def run(cmd: list[str], **kw) -> subprocess.CompletedProcess:
    """Run a command, raising a readable error that includes ffmpeg's stderr on failure."""
    res = subprocess.run(cmd, capture_output=True, text=True, **kw)
    if res.returncode != 0:
        tail = "\n".join(res.stderr.strip().splitlines()[-15:])
        raise RuntimeError(f"command failed ({res.returncode}): {' '.join(cmd[:4])} ...\n{tail}")
    return res


def media_duration(path: Path) -> float:
    res = run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)])
    return float(res.stdout.strip())


# --------------------------------------------------------------------------- #
# script.json
# --------------------------------------------------------------------------- #
def load_script(path: Path, fmt: str) -> dict:
    if not path.exists():
        sys.exit(f"{path} not found. Ask Claude to write it (see CLAUDE.md), or copy script.example.json.")
    data = json.loads(path.read_text(encoding="utf-8"))
    missing = [k for k in ("mood", "title", "description", "tags", "voiceover_text", "scenes") if k not in data]
    if missing:
        sys.exit(f"script.json is missing required keys: {', '.join(missing)}")
    if not data["scenes"]:
        sys.exit("script.json has no scenes")
    for i, sc in enumerate(data["scenes"]):
        if not sc.get("search_query") or float(sc.get("duration", 0)) <= 0:
            sys.exit(f"scene {i + 1} needs a search_query and a positive duration")
    if data["mood"] not in VALID_MOODS:
        log(f"  ! unknown mood {data['mood']!r}, using 'calm'")
        data["mood"] = "calm"
    if data.get("format", fmt) != fmt:
        log(f"  ! script.json says format={data['format']!r} but --format {fmt} was requested; using --format")
    return data


def fit_scene_durations(scenes: list[dict], total: float) -> list[float]:
    """Scale the planned scene durations so the video is exactly as long as the voiceover."""
    planned = [float(s["duration"]) for s in scenes]
    scale = total / sum(planned)
    durs = [d * scale for d in planned]
    if abs(scale - 1) > 0.25:
        log(f"  ! planned scene time {sum(planned):.1f}s vs voiceover {total:.1f}s; scaling scenes by x{scale:.2f}")
    return durs


# --------------------------------------------------------------------------- #
# Step A: voiceover
# --------------------------------------------------------------------------- #
def step_voiceover(text: str, fmt: str, voice: str) -> Path:
    import edge_tts

    out = TEMP / "voiceover.mp3"
    rate = FORMATS[fmt]["rate"]
    log(f"[A] Voiceover: {voice}, rate {rate}")

    async def go() -> None:
        await edge_tts.Communicate(text, voice, rate=rate).save(str(out))

    last: Exception | None = None
    for attempt in range(3):
        try:
            asyncio.run(go())
            if out.exists() and out.stat().st_size > 1000:
                log(f"    {media_duration(out):.1f}s -> {out.name}")
                return out
        except Exception as exc:  # noqa: BLE001 - network hiccups are retried
            last = exc
            log(f"    attempt {attempt + 1} failed: {exc}")
    raise RuntimeError(f"edge-tts failed after 3 attempts: {last}")


# --------------------------------------------------------------------------- #
# Step B: music
# --------------------------------------------------------------------------- #
def step_music(mood: str, duration: float) -> Path:
    out = TEMP / "bg_music.wav"
    log(f"[B] Music: mood={mood}, {duration:.1f}s")
    run([sys.executable, str(ROOT / "music_gen.py"), "--mood", mood, "--duration", f"{duration:.3f}",
         "--output", str(out)])
    return out


# --------------------------------------------------------------------------- #
# Step C: visuals
# --------------------------------------------------------------------------- #
def pixabay_search(key: str, query: str, page: int = 1) -> list[dict]:
    params = {"key": key, "q": query, "per_page": 8, "page": page, "safesearch": "true"}
    for attempt in range(3):
        try:
            r = requests.get(PIXABAY_URL, params=params, timeout=30)
            if r.status_code == 429:
                raise RuntimeError("Pixabay rate limit (429)")
            r.raise_for_status()
            return r.json().get("hits", [])
        except (requests.RequestException, RuntimeError, ValueError) as exc:
            if attempt == 2:
                log(f"    Pixabay query {query!r} failed: {exc}")
                return []
            import time
            time.sleep(2 * (attempt + 1))
    return []


def pick_video_url(hit: dict) -> str | None:
    vids = hit.get("videos", {})
    for size in ("large", "medium"):          # large first: more pixels to crop from for 9:16
        if vids.get(size, {}).get("url"):
            return vids[size]["url"]
    return None


def query_variants(query: str) -> list[str]:
    words = re.findall(r"[A-Za-z0-9']+", query)
    variants = [query]
    if len(words) > 2:
        variants += [" ".join(words[:2]), " ".join(words[-2:])]
    if len(words) > 1:
        variants += [words[0], words[-1]]
    variants += ["nature", "abstract background"]
    seen, out = set(), []
    for v in variants:
        if v not in seen:
            seen.add(v)
            out.append(v)
    return out


def download(url: str, dest: Path) -> None:
    if dest.exists() and dest.stat().st_size > 10_000:
        return
    part = dest.with_suffix(".part")
    with requests.get(url, stream=True, timeout=60) as r:
        r.raise_for_status()
        with open(part, "wb") as fh:
            for chunk in r.iter_content(1 << 18):
                fh.write(chunk)
    part.replace(dest)


def fetch_scene_clip(key: str, query: str, used: set[int]) -> tuple[int, Path]:
    """Find an unused Pixabay clip for `query`, download it, return (id, path)."""
    for q in query_variants(query):
        for page in (1, 2):
            for hit in pixabay_search(key, q, page):
                vid = int(hit["id"])
                url = pick_video_url(hit)
                if vid in used or not url:
                    continue
                dest = TEMP / f"pixabay_{vid}.mp4"
                try:
                    download(url, dest)
                except requests.RequestException as exc:
                    log(f"    download failed for {vid}: {exc}")
                    continue
                used.add(vid)
                if q != query:
                    log(f"    (no fresh result for {query!r}; used {q!r})")
                return vid, dest
    raise RuntimeError(f"no usable Pixabay video found for {query!r}")


def render_clip(src: Path, dst: Path, fmt: str, seconds: float) -> None:
    """Center-crop + scale to the exact target size, loop if the source is too short, trim to `seconds`."""
    w, h = FORMATS[fmt]["w"], FORMATS[fmt]["h"]
    vf = (f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,"
          f"crop={w}:{h},setsar=1,fps={FPS},format=yuv420p")
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-stream_loop", "-1", "-i", str(src), "-t", f"{seconds:.3f}", "-an", "-vf", vf,
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-r", str(FPS),
         "-movflags", "+faststart", str(dst)])


def step_visuals(scenes: list[dict], durations: list[float], fmt: str, key: str) -> list[Path]:
    log(f"[C] Visuals: {len(scenes)} scenes -> {FORMATS[fmt]['w']}x{FORMATS[fmt]['h']}")
    used: set[int] = set()
    clips: list[Path] = []
    for i, (sc, dur) in enumerate(zip(scenes, durations), start=1):
        vid, src = fetch_scene_clip(key, sc["search_query"], used)
        dst = TEMP / f"scene_{i:02d}_{fmt}.mp4"
        render_clip(src, dst, fmt, dur)
        log(f"    {i:02d}/{len(scenes)} {sc['search_query']!r} -> pixabay {vid}, {dur:.1f}s")
        clips.append(dst)
    return clips


# --------------------------------------------------------------------------- #
# Step D: captions
# --------------------------------------------------------------------------- #
def load_audio_16k(path: Path):
    """Decode any audio file to 16 kHz mono float32 with FFmpeg (avoids depending on PyAV's decoder)."""
    import numpy as np

    res = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                         capture_output=True)
    if res.returncode != 0:
        raise RuntimeError(f"could not decode {path.name}: {res.stderr.decode(errors='replace')[-300:]}")
    return np.frombuffer(res.stdout, dtype=np.float32)


def transcribe_words(audio: Path) -> list[dict]:
    from faster_whisper import WhisperModel

    log("[D] Captions: faster-whisper base.en (CPU)")
    model = WhisperModel("base.en", device="cpu", compute_type="int8")
    segments, _ = model.transcribe(load_audio_16k(audio), word_timestamps=True, language="en", vad_filter=False)
    words = []
    for seg in segments:
        for w in seg.words or []:
            text = w.word.strip()
            if text:
                words.append({"text": text, "start": float(w.start), "end": float(w.end)})
    if not words:
        raise RuntimeError("faster-whisper returned no words")
    log(f"    {len(words)} words")
    return words


def ass_time(t: float) -> str:
    t = max(0.0, t)
    cs = int(round(t * 100))
    h, rem = divmod(cs, 360000)
    m, rem = divmod(rem, 6000)
    s, c = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{c:02d}"


def ass_escape(text: str) -> str:
    return text.replace("\\", "").replace("{", "(").replace("}", ")")


def group_words(words: list[dict], min_n: int, max_n: int) -> list[list[dict]]:
    """Chunk words into caption lines of min_n..max_n words, preferring to break after punctuation."""
    groups: list[list[dict]] = []
    cur: list[dict] = []
    for w in words:
        cur.append(w)
        ends_clause = bool(re.search(r"[.!?,;:]$", w["text"]))
        if len(cur) >= max_n or (len(cur) >= min_n and ends_clause):
            groups.append(cur)
            cur = []
    if cur:
        if groups and len(cur) == 1:
            groups[-1].extend(cur)       # avoid a lonely trailing word
        else:
            groups.append(cur)
    return groups


def build_ass(words: list[dict], fmt: str, path: Path) -> None:
    font = os.environ.get("CAPTION_FONT", "Arial")
    if fmt == "short":
        w, h = 1080, 1920
        # Alignment 2 = bottom-centre; large MarginV lifts captions into the lower-middle of the frame
        style = (f"Style: Default,{font},100,&H00FFFFFF,&H000000FF,&H00000000,&H64000000,"
                 f"-1,0,0,0,100,100,0,0,1,8,3,2,40,40,520,1")
        groups = group_words(words, 2, 3)
    else:
        w, h = 1920, 1080
        # BorderStyle 3 = opaque box. libass paints the box with OutlineColour; both it and BackColour
        # are set to the same ~60% black so the box looks right in every renderer.
        style = (f"Style: Default,{font},46,&H00FFFFFF,&H000000FF,&H99000000,&H99000000,"
                 f"0,0,0,0,100,100,0,0,3,14,0,2,220,220,64,1")
        groups = group_words(words, 6, 8)

    lines = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}",
        "WrapStyle: 0", "ScaledBorderAndShadow: yes", "",
        "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,"
        "Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,"
        "MarginL,MarginR,MarginV,Encoding",
        style, "",
        "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text",
    ]

    def dialogue(start: float, end: float, text: str) -> str:
        return f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Default,,0,0,0,,{text}"

    for gi, grp in enumerate(groups):
        next_start = groups[gi + 1][0]["start"] if gi + 1 < len(groups) else None
        grp_end = grp[-1]["end"]
        if next_start is not None and next_start - grp_end < 0.35:
            grp_end = next_start                      # no flicker between lines
        else:
            grp_end += 0.12

        if fmt == "short":
            # Hormozi style: whole line shown, the word being spoken is highlighted yellow, line pops in.
            texts = [ass_escape(x["text"]).upper() for x in grp]
            for wi, word in enumerate(grp):
                start = word["start"]
                end = grp[wi + 1]["start"] if wi + 1 < len(grp) else grp_end
                end = max(end, start + 0.05)
                parts = [(r"{\c&H00E5FF&}" + t + r"{\c&HFFFFFF&}") if k == wi else t for k, t in enumerate(texts)]
                pop = r"{\fscx72\fscy72\t(0,110,\fscx100\fscy100)}" if wi == 0 else ""
                lines.append(dialogue(start, end, pop + " ".join(parts)))
        else:
            text = " ".join(ass_escape(x["text"]) for x in grp)
            lines.append(dialogue(grp[0]["start"], grp_end, text))

    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def step_captions(audio: Path, fmt: str) -> Path:
    words = transcribe_words(audio)
    ass = TEMP / "captions.ass"
    build_ass(words, fmt, ass)
    log(f"    -> {ass.name}")
    return ass


# --------------------------------------------------------------------------- #
# Step E: render + mix
# --------------------------------------------------------------------------- #
def step_render(clips: list[Path], ass: Path, voice: Path, music: Path, fmt: str, total: float) -> Path:
    OUTPUT.mkdir(exist_ok=True)
    out = OUTPUT / FORMATS[fmt]["out"]
    log(f"[E] Render: {out.relative_to(ROOT)}")

    concat = TEMP / "concat.txt"
    concat.write_text("".join(f"file '{c.name}'\n" for c in clips), encoding="utf-8")

    # Run from the project root with relative paths so the subtitles filter needs no drive-letter escaping.
    rel = lambda p: p.relative_to(ROOT).as_posix()  # noqa: E731
    filter_complex = (
        f"[0:v]subtitles={rel(ass)},format=yuv420p[v];"
        f"[1:a]volume={VOICE_VOLUME}[voice];"
        f"[2:a]volume={MUSIC_VOLUME}[music];"
        f"[voice][music]amix=inputs=2:duration=first:dropout_transition=0:normalize=0,"
        f"alimiter=limit=0.95[a]"
    )
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-f", "concat", "-safe", "0", "-i", rel(concat),
         "-i", rel(voice), "-i", rel(music),
         "-filter_complex", filter_complex, "-map", "[v]", "-map", "[a]",
         "-t", f"{total:.3f}", "-r", str(FPS),
         "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-movflags", "+faststart", rel(out)],
        cwd=str(ROOT))
    log(f"    {out.stat().st_size / 1e6:.1f} MB, {media_duration(out):.1f}s")
    return out


# --------------------------------------------------------------------------- #
# Step F: upload
# --------------------------------------------------------------------------- #
def step_upload(video: Path, script: dict, fmt: str) -> str:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload

    scopes = ["https://www.googleapis.com/auth/youtube.upload"]
    token_path, secrets_path = ROOT / "token.json", ROOT / "client_secrets.json"
    log("[F] Upload to YouTube (private)")

    creds = None
    if token_path.exists():
        creds = Credentials.from_authorized_user_file(str(token_path), scopes)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not secrets_path.exists():
                raise RuntimeError("client_secrets.json not found (create OAuth 'Desktop app' credentials "
                                   "in Google Cloud Console and save them next to pipeline.py)")
            flow = InstalledAppFlow.from_client_secrets_file(str(secrets_path), scopes)
            creds = flow.run_local_server(port=0)
        token_path.write_text(creds.to_json(), encoding="utf-8")

    title = script["title"][:100]
    description = script["description"]
    tags = [str(t) for t in script.get("tags", [])]
    if fmt == "short":
        if "#shorts" not in (title + description).lower():
            description = (description.rstrip() + "\n\n#Shorts").strip()
        if "shorts" not in [t.lower() for t in tags]:
            tags.append("Shorts")

    youtube = build("youtube", "v3", credentials=creds)
    body = {
        "snippet": {"title": title, "description": description, "tags": tags, "categoryId": "22"},
        "status": {"privacyStatus": "private", "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(str(video), mimetype="video/mp4", chunksize=8 * 1024 * 1024, resumable=True)
    request = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    response = None
    while response is None:
        status, response = request.next_chunk()
        if status:
            log(f"    uploaded {int(status.progress() * 100)}%")
    url = f"https://youtu.be/{response['id']}"
    log(f"    done (private): {url}")
    return url


# --------------------------------------------------------------------------- #
def main() -> int:
    ap = argparse.ArgumentParser(description="Script -> voiceover -> music -> footage -> captions -> video")
    ap.add_argument("--format", choices=list(FORMATS), default="short")
    ap.add_argument("--upload", action="store_true", help="upload the result to YouTube as a private video")
    ap.add_argument("--script", default="script.json", help="path to the script JSON (default: script.json)")
    args = ap.parse_args()

    load_dotenv(ROOT / ".env")
    key = os.environ.get("PIXABAY_API_KEY", "").strip()
    voice = os.environ.get("VOICE_NAME", "").strip() or "en-US-ChristopherNeural"
    if not key:
        sys.exit("PIXABAY_API_KEY is not set. Copy .env.example to .env and fill it in.")

    TEMP.mkdir(exist_ok=True)
    OUTPUT.mkdir(exist_ok=True)
    script = load_script(ROOT / args.script, args.format)
    log(f"Pipeline: {args.format} | {script['title']!r} | mood={script['mood']} | {len(script['scenes'])} scenes")

    try:
        voice_mp3 = step_voiceover(script["voiceover_text"], args.format, voice)
        total = media_duration(voice_mp3)
        music = step_music(script["mood"], total)
        durations = fit_scene_durations(script["scenes"], total)
        clips = step_visuals(script["scenes"], durations, args.format, key)
        ass = step_captions(voice_mp3, args.format)
        video = step_render(clips, ass, voice_mp3, music, args.format, total)
    except RuntimeError as exc:
        log(f"\nERROR: {exc}")
        return 1
    log(f"\nRendered: {video.relative_to(ROOT)}")
    if args.upload:
        try:
            step_upload(video, script, args.format)
        except Exception as exc:  # noqa: BLE001 - the render is already safe on disk
            log(f"\nUPLOAD FAILED (video is still at {video.relative_to(ROOT)}): {exc}")
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
