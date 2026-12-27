# YouTube automation workflow (Shorts + long-form)

This repo turns a topic into a finished video with zero paid services:
Claude writes `script.json` -> `pipeline.py` makes voiceover (edge-tts), music (`music_gen.py`),
stock footage (Pixabay), word-level captions (faster-whisper) and renders with FFmpeg.

## One-time setup (check before the first run)

- `venv/` exists. Run everything with it: `source venv/bin/activate` (Windows: `venv\Scripts\activate`).
- `.env` exists (copy `.env.example`) with `PIXABAY_API_KEY` and `VOICE_NAME`. If `.env` is missing or the key is blank, ask the user for it; never invent one.
- `ffmpeg` and `ffprobe` are on PATH. `fluidsynth` is optional (music falls back to a built-in synth).
- Upload only: `client_secrets.json` (Google OAuth "Desktop app" credentials) next to `pipeline.py`. `token.json` is created on first upload.

## Trigger: "Create a Short about [TOPIC]"

1. **Write the script** and save it to `script.json` with `"format": "short"`:
   - `voiceover_text`: punchy, about **120 words** (target 45-55 s spoken). The first sentence is a hook that lands in the first ~1.5 s (a bold claim, a question, "Wait."). No greeting, no "in this video". Short sentences, concrete facts, one idea per sentence, a one-line payoff or call to action at the end ("Follow for more.").
   - Write for the ear: plain text only, no stage directions, no emojis, no markdown, no hashtags, spell out symbols and numbers the way they should be spoken.
   - `mood`: exactly one of `calm`, `mysterious`, `energetic`, `cinematic`, chosen to fit the topic.
   - `scenes`: **8-12** fast-paced scenes, **4-5 s each**, in narration order, each `{"search_query": "...", "duration": N}`.
   - `title` (<= 100 chars, curiosity-driven), `description` (2-3 sentences + 2-4 hashtags), `tags` (6-10 strings).
2. **Run** `python pipeline.py --format short`.
3. **Verify** `output/final_short.mp4` rendered cleanly (see "Verification"), then **ask the user whether to upload** it with `python pipeline.py --format short --upload`.

## Trigger: "Create a long-form video about [TOPIC]" (optionally with a length in minutes)

1. **Write the script** and save it to `script.json` with `"format": "long"`:
   - `voiceover_text`: structured and engaging. Default **750-1,000 words** (5-7 min). If the user gives a length, scale at roughly **150 words per minute**. Shape: hook (first 2 sentences) -> one-sentence promise -> 3-6 clearly separated sections, each with a concrete example or story -> recap -> closing line. Vary sentence length, use transitions, avoid padding. Same plain-text-for-the-ear rules as above.
   - `mood`: exactly one of `calm`, `mysterious`, `energetic`, `cinematic`.
   - `scenes`: **30-50** varied visual scenes, **8-12 s each**, following the narration section by section. Do not let one search query repeat more than twice.
   - `title`, `description` (a paragraph plus 3-5 hashtags; add a simple timestamp list if there are sections), `tags` (8-15 strings).
2. **Run** `python pipeline.py --format long`.
3. **Verify** `output/final_long.mp4` rendered cleanly, then **ask the user whether to upload** it with `python pipeline.py --format long --upload`.

## Trigger: "Create a ball simulator Short" (procedural, no stock footage or voiceover)

Uses `ball_sim.py` instead of `pipeline.py`; it needs no `script.json`, no Pixabay key and no internet.

1. **Run** `python ball_sim.py` (about 90 s). Output: `output/ball_short.mp4`, 1080x1920, 30 s.
   - Gimmick: one ball in a neon ring; every wall bounce spawns another ball (counter on screen), each bounce plays a pentatonic note over `energetic` music, and the last 4 s pull everything back into one ball so the Short loops.
   - Tweaks: `--seed N` (different chaos), `--cap N` (max balls), `--spawn-cd S` (lower = faster growth), `--duration S`, `--mood ...`. `--dry-run` prints the ball-count timeline without rendering.
   - For a *different* ball gimmick, edit `Sim` (physics rules) and the text in `render()` in `ball_sim.py`, and update `METADATA` (title/description/tags).
2. **Verify** as in "Verification" (1080x1920, h264 + aac, 30 fps, 30 s) and look at frames near 1 s, 15 s and 29.9 s: counter and text readable, first and last frames match.
3. **Ask the user whether to upload**; `python ball_sim.py --upload` uses the same private upload as `pipeline.py`.

## Trigger: "Create a What If video about [TOPIC]" (animated story, DOOMPERK-style, long-form)

Real 3D cartoon animation (no stock footage, no Pixabay): `story_video.py` turns `story.json` into scenes that
`story3d/` renders with three.js in headless Chromium: rigged characters with lip-sync, modelled sets and props,
real lights, shadows and camera moves, 3D title text; Python adds voices, sound effects, music and captions.
Needs Node.js 18+ and Playwright's Chromium (preinstalled in Claude's cloud container; elsewhere run once `cd story3d && npm install && npm i --no-save playwright && npx playwright install chromium`). three.js itself is installed automatically. `--look 2d` gives the older flat cartoon (`story_art.py`), which needs none of this. On a machine with a GPU on Linux set `STORY3D_GPU=1`.

1. **Write `story.json`** (see `story.example.json` for every field):
   - Format of the channel being imitated: first-person "What if YOU ..." premise, escalating consequences, a twist, a closing question. Titles like "What If Your Body Turned to STEEL Overnight?" (curiosity + one ALL-CAPS word).
   - `scenes[].narration`: the spoken story, **8-25 words per scene**, plain text for the ear (no emojis/markdown). Default **~1,800-2,300 words = 12-15 min** (about 150 words/min) => roughly **100-140 scenes**. Structure: hook (what if + immediate stakes) -> day/phase 1 (fun) -> complications -> big twist/escalation -> climax -> reflective ending + "let me know in the comments".
   - Per scene visuals (one idea per scene, change something every scene):
     - `set`: city, ruins, room, classroom, space, desert, forest, lab, ocean, sky, void, arena. `time`: day, dusk, night, red, purple, void. Scenes inherit `set`, `time` and `chars` from the previous scene when omitted.
     - `chars`: `{"id","x"(0-1),"pose","emotion","to_x","scale","fx","aura","enter","rot","flip","label"}`. Poses: idle walk run jump point shock fall float flex cheer sad dance punch sit. Emotions: neutral happy shocked sad angry smug. `fx` per character: stone, steel, ghost, big. `enter`: pop or drop. `aura`: hex colour glow. The narrator (`"narrator": true` in `characters`) lip-syncs to the voice; set `"speaker": null` on a scene for no lip-sync.
     - Character voices (kokoro only): give side characters a `"voice"` (Kokoro id, e.g. `af_bella`, `bf_emma`, `am_onyx`) and split a scene with dialogue into `lines`: `[{"text": "She whispers,"}, {"who": "mia", "text": "He will starve in nine days."}]`. A line without `who` is the narrator; a `who` that is not a defined character needs its own `"voice"` (e.g. an unnamed scientist). The lines must add up to `narration` word for word (other engines read `narration` with one voice). The speaking character lip-syncs during their line; the hero (narrator) uses the narrator voice.
     - `props`: `{"kind","x","y"(0-1),"size","anim"(float|spin|pulse|none),"color","at","front"}`. Kinds: star bolt heart skull planet clock brain flame shield crown blackhole explosion question exclaim sword rock orb coin.
     - `text` / `texts`: big kinetic words on key beats only (`"DAY 1"`, `"LEVEL 999"`), `{"text","at","style"(slam|pop),"color"}`. At most one every 3-4 scenes.
     - 3D shots are automatic: a wide shot from a varied angle, a close-up of a side character while they speak their `lines`, and one reframing cut in scenes over ~6 s. Override with `shot`: wide, medium, low (hero angle) or high. Props that would hide behind a head are moved aside.
     - `camera`: zoom_in (default) zoom_out pan_left pan_right punch_in rise static shake. `fx`: shake, quake, speedlines, flash (+`flash_at`). `particles`: embers snow sparkles dust. `tint` + `tint_alpha` for mood. `fade_in` on the first scene, `fade_out` on the last. `sfx`: ["whoosh","impact","boom","ding","rise"] extras (text slams and flashes add their own).
   - Top level: `title`, `description` (+3-5 hashtags), `tags`, `mood` (calm|mysterious|energetic|cinematic), `thumbnail_text` (<= 4 punchy words), `thumbnail_scene` (index of the most dramatic scene), and `characters` (define a hero and any side characters: skin, hair [spiky|bob|long|mohawk|cap|bald], hair_color, shirt, pants, accessory [glasses|cape|crown], emblem, and for 3D `outfit` [coat = lab coat | uniform = officer], `shoes`, `eyes` colour).
2. **Check visuals cheaply first:** `python story_video.py --limit 8 --scale 0.5 --no-captions` (half-res, first 8 scenes), then look at a few frames. Fix anything that looks off.
3. **Render:** `python story_video.py` (3D without a GPU: ~0.3 s per frame on 4 cores, so a 10 min video takes ~1.5-2 hours, run it in the background; `--look 2d` takes ~20 min; scene clips are cached in `temp/story/clips`, so edits only re-render changed scenes, but editing `story3d/*.js` re-renders all). Output: `output/final_story.mp4` and `output/story_thumbnail.png`.
4. **Verify** (1920x1080, h264 + aac, 30 fps, duration 10-15 min, frames show readable captions/text), then **ask the user whether to upload**: `python story_video.py --upload` (private). The thumbnail must be set manually in YouTube Studio.
5. Offline smoke test without edge-tts: add `--tts espeak` (robotic voice, for checking visuals/sync only).
6. Other voices: `--tts kokoro` is the best free offline voice (Kokoro-82M, downloads ~350 MB into `assets/voices/kokoro/` once; default American male `am_michael` for the narrator, set `"kokoro_voice"` in story.json (the black hole story uses `am_liam`) or `KOKORO_VOICE` in .env, e.g. `am_fenrir`, `am_puck`, `af_heart`). `--tts piper` is a lighter free offline neural voice (downloads once into `assets/voices/`). `--tts eleven` uses ElevenLabs narration you generated beforehand: ElevenLabs allows ~5,000 characters per request, so generate the narration in 2-3 parts (consecutive scenes joined with spaces, at scene boundaries; `eleven_flash_v2_5` costs 0.5 credit/char, `eleven_v4` 1 credit/char), save the parts as mp3, then run `python eleven_split.py --story story.json --part part0.mp3 0-29 --part part1.mp3 30-58 ...` (scene ranges are inclusive) to align them with whisper and cut one wav per scene into `temp/story/eleven/`, then `python story_video.py --tts eleven`. Never regenerate paid audio just to retry a failed step.

## `script.json` schema

```json
{
  "format": "short | long",
  "mood": "calm | mysterious | energetic | cinematic",
  "title": "...",
  "description": "...",
  "tags": ["..."],
  "voiceover_text": "...",
  "scenes": [{"search_query": "octopus underwater", "duration": 4}]
}
```

See `script.example.json` for a complete Short.

## Writing good `search_query` values (Pixabay stock footage)

- 1-3 common, concrete, filmable words: `city night traffic`, `hands typing keyboard`, `ocean waves`. Pixabay's library is generic stock, so avoid brand names, people's names, specific events, and abstract ideas ("inflation", "betrayal").
- Translate abstract narration into a visual metaphor ("stock market" -> `stock chart screen`, "fear" -> `dark corridor`).
- Make every query in a video different, so no two scenes look alike. The pipeline already refuses to reuse a clip within one video and falls back to simpler queries if a search comes up empty.
- Keep scene durations summing to roughly the expected voiceover length (about 2.7 spoken words per second for Shorts, 2.6 for long-form). The pipeline rescales scene lengths to the real voiceover duration anyway, so small errors are fine.

## Verification (do this before reporting success)

- The pipeline exits with code 0 and prints `Rendered: output/final_<format>.mp4`.
- `ffprobe -v error -show_entries stream=codec_name,width,height,r_frame_rate -show_entries format=duration -of compact output/final_<format>.mp4` shows h264 + aac, **1080x1920** (short) or **1920x1080** (long), 30 fps. Shorts should be under 60 s; if over, shorten `voiceover_text` and rerun.
- Grab a frame (`ffmpeg -ss 5 -i output/final_<format>.mp4 -frames:v 1 temp/check.png`) and look at it: captions visible and readable, footage fills the frame.
- If a step fails, read the error, fix the cause (bad key, empty query, network) and rerun; do not report success on a partial render. Downloaded clips are cached in `temp/`, so reruns are fast.
- Never pass `--upload` unless the user said yes. Uploads are always `private`; the user publishes manually in YouTube Studio.

## Files

- `pipeline.py` orchestrator (`--format short|long`, `--upload`, `--script path`)
- `ball_sim.py` procedural ball-simulator Short (`--seed`, `--cap`, `--spawn-cd`, `--duration`, `--upload`)
- `story_video.py` animated What If videos (`--look 3d|2d`, `--limit`, `--scale`, `--tts`, `--no-captions`, `--upload`); input `story.json`, example `story.example.json`
- `story3d/` the 3D renderer: `render.mjs` (worker: Chromium -> ffmpeg), `director.js` (shots, camera, titles, effects), `characters.js` (rig, faces, poses), `props.js`, `sets.js` (environments, lighting per time of day), `util.js`; `story_art.py` is the 2D look and thumbnail text
- `eleven_split.py` cuts ElevenLabs narration parts into per-scene wavs for `story_video.py --tts eleven`
- `music_gen.py` standalone music generator (`--mood`, `--duration`, `--output`); also usable on its own
- `script.json` written by Claude per video; `temp/` working files; `output/` finished videos
- `assets/` auto-downloaded SoundFont; `.env`, `client_secrets.json`, `token.json` are secrets and are git-ignored
