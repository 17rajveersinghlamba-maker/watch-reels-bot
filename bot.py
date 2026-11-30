#SKIBIDI
import asyncio
import json
import math
import os
import random
import subprocess
import textwrap
import time

import edge_tts
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont

# =========================================================
# THE CHRONO ARCHIVE — ANIMATED EXPLAINER REEL BOT
# =========================================================

IG_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
GH_TOKEN = os.getenv("GH_MODELS_TOKEN", "").strip()
TOPIC = os.getenv("TOPIC", "").strip()

GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v24.0").strip()
VOICE = os.getenv("VOICE_NAME", "en-US-GuyNeural").strip()
DRY_RUN = os.getenv("DRY_RUN", "").strip().lower() in ("1", "true", "yes")

W, H = 1080, 1920
FPS = 30
WORK = "work"

os.makedirs(WORK, exist_ok=True)

TOPICS = [
    "The tourbillon: the watch complication invented to fight gravity",
    "The quartz crisis and how Switzerland almost lost watchmaking",
    "The strange story of the first wristwatch",
    "How a mechanical watch actually works",
    "The invention of the chronograph",
    "Why Rolex became a cultural phenomenon",
    "The history of the dive watch",
    "The watch that went to the Moon",
    "How a GMT watch tracks two time zones",
    "Why mechanical watches use jewels",
    "The mystery of the minute repeater",
    "How perpetual calendars know the date",
    "Why watch movements beat at different frequencies",
    "The automatic rotor: a tiny spinning power plant",
    "How a mainspring stores energy",
    "The history of the watch escapement",
    "Why a watch can gain or lose time",
    "The weirdest watch complications ever invented",
    "The story of the world's thinnest watches",
    "Why some watches cost more than supercars",
    "The watchmaking battle between Japan and Switzerland",
    "How a chronograph measures elapsed time",
    "The story of the helium escape valve",
    "The history of the moonphase complication",
    "The watch industry's most ridiculous inventions",
    "Why vintage watches are so collectible",
    "The invention that made pocket watches obsolete",
    "How a watchmaker assembles a mechanical movement",
    "The history of the iconic racing chronograph",
    "What actually happens when you wind a watch",
]

# =========================================================
# HELPERS
# =========================================================

def log(msg):
    print(msg, flush=True)


def cmd(args):
    log("RUN: " + " ".join(str(x) for x in args))
    subprocess.run(args, check=True)


def get_font(size, bold=True):
    paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    ]
    for p in paths:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def clean_json(text):
    text = (text or "").strip()
    text = text.replace("```json", "").replace("```", "").strip()
    start = text.find("{")
    end = text.rfind("}")
    if start >= 0 and end > start:
        text = text[start:end + 1]
    return json.loads(text)


# =========================================================
# RESEARCH
# =========================================================

def research_topic(topic):
    log(f"Researching: {topic}")
    chunks = []
    try:
        r = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": topic,
                "format": "json",
            },
            headers={"User-Agent": "ChronoArchiveReelBot/2.0"},
            timeout=25,
        )
        r.raise_for_status()
        results = r.json().get("query", {}).get("search", [])
        for item in results[:2]:
            title = item["title"]
            page = requests.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "prop": "extracts",
                    "explaintext": 1,
                    "exchars": 2500,
                    "titles": title,
                    "format": "json",
                },
                headers={"User-Agent": "ChronoArchiveReelBot/2.0"},
                timeout=25,
            )
            page.raise_for_status()
            pages = page.json().get("query", {}).get("pages", {})
            for p in pages.values():
                extract = p.get("extract", "")
                if extract:
                    chunks.append(extract)
    except Exception as e:
        log(f"Research fallback: {e}")
    return "\n\n".join(chunks)[:7000]


# =========================================================
# SCRIPT WRITER (HOOK-FIRST EXPLAINER)
# =========================================================

def build_prompt(topic, facts):
    return f"""
You are the lead writer and motion director for THE CHRONO ARCHIVE, a high-retention
horology explainer series on Instagram Reels.

TOPIC:
{topic}

FACTS / CONTEXT:
{facts[:6000]}

Write a punchy 28-40 second explainer with 5 to 6 scenes.
Strict rules:
- Scene 1 MUST be a sharp, immediate hook (a paradox, myth-bust, or bold mechanical truth). Never say "welcome back" or "in today's video".
- Sound like a smart, sharp explainer creator—clear, vivid, zero fluff.
- Keep each scene's "narration" around 9-15 spoken words so pacing stays tight.
- "anim_type" must be one of: "gears", "escapement", "dial", "pulse".
- "stat" is a short 1-3 word callout badge (e.g. "28,800 VPH", "ZERO BATTERY", "GRAVITY TRAP").
- "screen_text" is bold uppercase, max 4 words.
- Final scene delivers a sharp payoff/takeaway.

Return ONLY valid JSON:
{{
  "title": "3-5 word title",
  "caption": "2 short sentences + 5 relevant hashtags",
  "scenes": [
    {{
      "narration": "spoken line",
      "anim_type": "gears",
      "stat": "28,800 VPH",
      "screen_text": "GRAVITY KILLS ACCURACY"
    }}
  ]
}}"""


def call_gemini(prompt):
    if not GEMINI_KEY:
        return None
    for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            r = requests.post(
                url,
                params={"key": GEMINI_KEY},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "temperature": 0.85,
                        "responseMimeType": "application/json",
                    },
                },
                timeout=75,
            )
            if r.status_code != 200 or not r.text.strip():
                log(f"Gemini [{model}] HTTP {r.status_code}")
                continue
            raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            ep = clean_json(raw)
            if isinstance(ep, dict) and len(ep.get("scenes", [])) >= 4:
                log(f"Script generated via Gemini [{model}].")
                return ep
        except Exception as e:
            log(f"Gemini [{model}] error: {e}")
    return None


def call_github_models(prompt):
    if not GH_TOKEN:
        return None
    models = [
        os.getenv("MODEL", "openai/gpt-4o-mini").strip(),
        "openai/gpt-4.1-mini",
        "meta/Llama-3.3-70B-Instruct",
    ]
    headers = {
        "Authorization": f"Bearer {GH_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
    }
    for model in models:
        if not model:
            continue
        try:
            r = requests.post(
                "https://models.github.ai/inference/chat/completions",
                headers=headers,
                json={
                    "model": model,
                    "temperature": 0.8,
                    "messages": [{"role": "user", "content": prompt}],
                },
                timeout=60,
            )
            if r.status_code != 200 or not r.text.strip():
                log(f"GitHub Models [{model}] HTTP {r.status_code}")
                continue
            raw = r.json()["choices"][0]["message"]["content"]
            ep = clean_json(raw)
            if isinstance(ep, dict) and len(ep.get("scenes", [])) >= 4:
                log(f"Script generated via GitHub Models [{model}].")
                return ep
        except Exception as e:
            log(f"GitHub Models [{model}] error: {e}")
    return None


def fallback_episode(topic):
    return {
        "title": topic[:40],
        "caption": f"{topic}. Mechanical watchmaking engineered out of pure physics.\n\n#horology #watches #watchmaking #mechanicalwatch #thechronoarchive",
        "scenes": [
            {
                "narration": "A mechanical watch has no battery, yet it chops time into tiny slices all day.",
                "anim_type": "escapement",
                "stat": "NO BATTERY",
                "screen_text": "PURE PHYSICS ON WRIST",
            },
            {
                "narration": "A coiled mainspring unspools tension, pushing torque through a train of brass gears.",
                "anim_type": "gears",
                "stat": "TORQUE TRAIN",
                "screen_text": "STORED ENERGY MOVES",
            },
            {
                "narration": "Without regulation, that spring would unwind in seconds and spin the hands wildly.",
                "anim_type": "pulse",
                "stat": "4 HZ BEAT",
                "screen_text": "CONTROL IS EVERYTHING",
            },
            {
                "narration": "The escapement locks and releases rhythmically, turning raw pull into measured ticks.",
                "anim_type": "dial",
                "stat": "28,800 VPH",
                "screen_text": "LOCK, RELEASE, TICK",
            },
            {
                "narration": "Every second you see is a tiny mechanical tug-of-war balanced to perfection.",
                "anim_type": "gears",
                "stat": "THE CHRONO ARCHIVE",
                "screen_text": "TIME ENGINEERED LIVE",
            },
        ],
    }


def generate_episode(topic, facts):
    prompt = build_prompt(topic, facts)
    ep = call_gemini(prompt)
    if ep:
        return ep
    ep = call_github_models(prompt)
    if ep:
        return ep
    log("Using built-in hook explainer script.")
    return fallback_episode(topic)


# =========================================================
# ANIMATED MOTION GRAPHIC GENERATOR (NO STOCK PHOTOS)
# =========================================================

def draw_gear(draw, cx, cy, outer_r, inner_r, teeth, angle_deg, fill, outline, width=4):
    pts = []
    step = (2.0 * math.pi) / (teeth * 2)
    base_rad = math.radians(angle_deg)
    for i in range(teeth * 2):
        r = outer_r if i % 2 == 0 else inner_r
        a = base_rad + i * step
        pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
    if len(pts) >= 3:
        draw.polygon(pts, fill=fill, outline=outline)
    hub_r = int(inner_r * 0.45)
    if hub_r > 4:
        draw.ellipse((cx - hub_r, cy - hub_r, cx + hub_r, cy + hub_r), fill=(16, 18, 24), outline=outline, width=width)
        spoke_r = int(inner_r * 0.85)
        for s in range(4):
            sa = base_rad + s * (math.pi / 2.0)
            draw.line((cx, cy, cx + spoke_r * math.cos(sa), cy + spoke_r * math.sin(sa)), fill=outline, width=max(3, width - 1))


def render_animated_frame(t, duration, anim_type, stat_text, screen_text, scene_idx):
    progress = max(0.0, min(1.0, t / max(0.1, duration)))
    img = Image.new("RGB", (W, H), (10, 12, 18))
    d = ImageDraw.Draw(img)

    # Subtle animated blueprint grid
    grid_step = 90
    shift_x = int((t * 18) % grid_step)
    shift_y = int((t * 12) % grid_step)
    grid_col = (20, 25, 36)
    for x in range(-grid_step + shift_x, W + grid_step, grid_step):
        d.line((x, 0, x, H), fill=grid_col, width=1)
    for y in range(240 + shift_y, 1360 + grid_step, grid_step):
        d.line((0, y, W, y), fill=grid_col, width=1)

    cx, cy = W // 2, 790
    gold = (224, 178, 86)
    brass = (156, 114, 44)
    cyan = (96, 210, 235)
    warm = (242, 236, 222)

    if anim_type == "escapement":
        # Oscillating balance wheel + pallet fork indicator
        osc = math.sin(t * 14.0)
        wheel_angle = osc * 42.0
        d.ellipse((cx - 310, cy - 310, cx + 310, cy + 310), outline=(42, 50, 66), width=3)
        d.ellipse((cx - 230, cy - 230, cx + 230, cy + 230), outline=gold, width=14)
        for k in range(12):
            ang = math.radians(wheel_angle + k * 30.0)
            x1 = cx + int(195 * math.cos(ang))
            y1 = cy + int(195 * math.sin(ang))
            x2 = cx + int(225 * math.cos(ang))
            y2 = cy + int(225 * math.sin(ang))
            d.line((x1, y1, x2, y2), fill=warm, width=5)
        for sp in range(3):
            ang = math.radians(wheel_angle + sp * 120.0)
            d.line((cx, cy, cx + int(220 * math.cos(ang)), cy + int(220 * math.sin(ang))), fill=brass, width=8)
        # Escape wheel stepping below
        step_angle = math.floor(t * 4.0) * 24.0 + min(1.0, (t * 4.0) % 1.0 * 4.0) * 24.0
        draw_gear(d, cx, cy + 250, 125, 102, 15, step_angle, (28, 32, 44), cyan, width=4)

    elif anim_type == "dial":
        # Precision watch dial + sweeping seconds hand
        d.ellipse((cx - 270, cy - 270, cx + 270, cy + 270), fill=(16, 20, 29), outline=gold, width=10)
        d.ellipse((cx - 245, cy - 245, cx + 245, cy + 245), outline=(65, 74, 92), width=3)
        for m in range(60):
            ang = math.radians(m * 6.0 - 90.0)
            r_in = 215 if m % 5 == 0 else 230
            r_out = 242
            w_line = 6 if m % 5 == 0 else 2
            col = gold if m % 5 == 0 else (110, 122, 145)
            d.line(
                (cx + int(r_in * math.cos(ang)), cy + int(r_in * math.sin(ang)),
                 cx + int(r_out * math.cos(ang)), cy + int(r_out * math.sin(ang))),
                fill=col,
                width=w_line,
            )
        sec_ang = math.radians(t * 95.0 - 90.0)
        min_ang = math.radians(t * 18.0 - 90.0)
        d.line((cx, cy, cx + int(165 * math.cos(min_ang)), cy + int(165 * math.sin(min_ang))), fill=warm, width=10)
        d.line((cx, cy, cx + int(215 * math.cos(sec_ang)), cy + int(215 * math.sin(sec_ang))), fill=cyan, width=5)
        d.ellipse((cx - 14, cy - 14, cx + 14, cy + 14), fill=gold)

    elif anim_type == "pulse":
        # Live beat frequency waveform
        wave_w = 820
        start_x = (W - wave_w) // 2
        d.rounded_rectangle((start_x - 30, cy - 210, start_x + wave_w + 30, cy + 210), radius=24, fill=(15, 19, 28), outline=(45, 55, 75), width=3)
        pts = []
        for px in range(0, wave_w + 1, 8):
            phase = (px / 110.0) - (t * 9.0)
            # Sharp beat peaks
            env = math.exp(-((math.sin(phase * math.pi) ** 2) * 5.0))
            amp = 145.0 * (0.22 + 0.78 * env) * math.sin(phase * 14.0)
            pts.append((start_x + px, int(cy + amp)))
        if len(pts) > 1:
            d.line(pts, fill=cyan, width=6)

    else:
        # Interlocking mechanical gear train ("gears")
        draw_gear(d, cx - 115, cy - 75, 185, 154, 14, t * 48.0, (26, 30, 42), gold, width=5)
        draw_gear(d, cx + 145, cy + 70, 145, 118, 12, -(t * 48.0 * (14.0 / 12.0)) + 15.0, (22, 26, 38), cyan, width=4)
        draw_gear(d, cx - 80, cy + 195, 110, 88, 10, (t * 48.0 * (14.0 / 10.0)) + 8.0, (20, 24, 34), brass, width=4)

    # Top header
    brand_font = get_font(34)
    sub_font = get_font(28)
    d.text((60, 68), "THE CHRONO ARCHIVE", font=brand_font, fill=gold)
    d.text((60, 116), f"0{scene_idx + 1} / EXPLAINER", font=sub_font, fill=(165, 176, 196))

    # Progress bar across top
    bar_y = 172
    d.rectangle((60, bar_y, W - 60, bar_y + 6), fill=(32, 38, 52))
    d.rectangle((60, bar_y, 60 + int((W - 120) * progress), bar_y + 6), fill=gold)

    # Stat pill badge
    stat_clean = (stat_text or "HOROLOGY").upper()[:20]
    stat_font = get_font(30)
    sbox = d.textbbox((0, 0), stat_clean, font=stat_font)
    sw = sbox[2] - sbox[0]
    pill_w = sw + 44
    pill_x = (W - pill_w) // 2
    pill_y = 1230
    d.rounded_rectangle((pill_x, pill_y, pill_x + pill_w, pill_y + 56), radius=28, fill=(24, 30, 44), outline=gold, width=3)
    d.text((pill_x + 22, pill_y + 11), stat_clean, font=stat_font, fill=gold)

    # Main kinetic screen text
    main_font = get_font(76)
    lines = textwrap.wrap((screen_text or "").upper(), width=18)[:3]
    y = 1350
    # Animate entrance pop over first 0.25s
    pop = min(1.0, t / 0.22)
    y_offset = int((1.0 - pop) * 28)

    for line in lines:
        bbox = d.textbbox((0, 0), line, font=main_font, stroke_width=4)
        tw = bbox[2] - bbox[0]
        x = (W - tw) // 2
        d.text(
            (x, y + y_offset),
            line,
            font=main_font,
            fill=warm,
            stroke_width=4,
            stroke_fill=(6, 8, 12),
        )
        y += 102

    return np.asarray(img, dtype=np.uint8)


# =========================================================
# VOICE + SUBTLE MECHANICAL AUDIO BED
# =========================================================

async def make_voice(text, output):
    comm = edge_tts.Communicate(text=text, voice=VOICE, rate="+6%", pitch="+0Hz")
    await comm.save(output)


def audio_duration(path):
    out = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path,
    ])
    return float(out.decode().strip())


def build_ambient_bed(duration, out_wav):
    sr = 44100
    n_samples = max(sr, int(duration * sr))
    t = np.arange(n_samples, dtype=np.float64) / sr

    # Warm subtle low drone + faint mechanical tick pulse every 0.5s
    pad = 0.018 * np.sin(2.0 * np.pi * 65.41 * t) + 0.010 * np.sin(2.0 * np.pi * 98.0 * t)
    tick_phase = (t * 2.0) % 1.0
    tick_env = np.where(tick_phase < 0.015, np.exp(-tick_phase * 260.0), 0.0)
    ticks = 0.035 * tick_env * np.sin(2.0 * np.pi * 1950.0 * t)

    bed = np.clip(pad + ticks, -0.3, 0.3)
    pcm = (bed * 32767.0).astype(np.int16).tobytes()

    cmd([
        "ffmpeg", "-y",
        "-f", "s16le",
        "-ar", str(sr),
        "-ac", "1",
        "-i", "pipe:0",
        "-c:a", "pcm_s16le",
        out_wav,
    ]) if False else None

    proc = subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "s16le",
            "-ar", str(sr),
            "-ac", "1",
            "-i", "pipe:0",
            "-c:a", "pcm_s16le",
            out_wav,
        ],
        input=pcm,
        check=True,
    )
    return proc.returncode == 0


def render_scene_pipe(scene, idx):
    narration = (scene.get("narration") or "").strip()
    anim_type = (scene.get("anim_type") or "gears").strip().lower()
    stat_text = (scene.get("stat") or "HOROLOGY").strip()
    screen_text = (scene.get("screen_text") or "").strip()

    voice_mp3 = f"{WORK}/voice_{idx}.mp3"
    bed_wav = f"{WORK}/bed_{idx}.wav"
    mixed_wav = f"{WORK}/mixed_{idx}.wav"
    clip_mp4 = f"{WORK}/scene_{idx}.mp4"

    asyncio.run(make_voice(narration, voice_mp3))
    dur = audio_duration(voice_mp3) + 0.25
    build_ambient_bed(dur, bed_wav)

    # Mix voice loud and clear with quiet ambient/tick bed
    cmd([
        "ffmpeg", "-y",
        "-i", voice_mp3,
        "-i", bed_wav,
        "-filter_complex", "[0:a]volume=1.15[v];[1:a]volume=0.45[b];[v][b]amix=inputs=2:duration=first:dropout_transition=0.2[aout]",
        "-map", "[aout]",
        "-c:a", "pcm_s16le",
        mixed_wav,
    ])

    total_frames = max(30, int(round(dur * FPS)))

    proc = subprocess.Popen(
        [
            "ffmpeg", "-y",
            "-f", "rawvideo",
            "-vcodec", "rawvideo",
            "-s", f"{W}x{H}",
            "-pix_fmt", "rgb24",
            "-r", str(FPS),
            "-i", "pipe:0",
            "-i", mixed_wav,
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "22",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "192k",
            "-shortest",
            clip_mp4,
        ],
        stdin=subprocess.PIPE,
    )

    try:
        for f_idx in range(total_frames):
            frame_rgb = render_animated_frame(f_idx / FPS, dur, anim_type, stat_text, screen_text, idx)
            proc.stdin.write(frame_rgb.tobytes())
    finally:
        proc.stdin.close()
        ret = proc.wait()
        if ret != 0:
            raise subprocess.CalledProcessError(ret, "ffmpeg rawvideo pipe")

    return clip_mp4


def render_all_scenes(scenes):
    clips = []
    for i, sc in enumerate(scenes):
        if not (sc.get("narration") or "").strip():
            continue
        log(f"Rendering animated scene {i + 1}/{len(scenes)} ({sc.get('anim_type', 'gears')})")
        clips.append(render_scene_pipe(sc, i))

    if len(clips) < 3:
        raise RuntimeError("Fewer than 3 scenes rendered")

    concat_txt = f"{WORK}/concat.txt"
    with open(concat_txt, "w", encoding="utf-8") as f:
        for c in clips:
            f.write("file '" + os.path.abspath(c) + "'\n")

    final_mp4 = f"{WORK}/final_reel.mp4"
    cmd([
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", concat_txt,
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        final_mp4,
    ])
    log(f"Final explainer Reel: {final_mp4} ({audio_duration(final_mp4):.1f}s)")
    return final_mp4


# =========================================================
# INSTAGRAM REEL UPLOAD
# =========================================================

def publish(video_path, caption):
    if not IG_ID or not IG_TOKEN:
        raise RuntimeError("Instagram credentials missing")

    graph_host = "https://graph.instagram.com" if IG_TOKEN.startswith("IG") else "https://graph.facebook.com"
    base = f"{graph_host}/{GRAPH_VERSION}"
    file_size = os.path.getsize(video_path)

    r = requests.post(
        f"{base}/{IG_ID}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
        timeout=90,
    )
    log(f"Create container: {r.text}")
    r.raise_for_status()

    data = r.json()
    container_id = data.get("id")
    upload_uri = data.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{container_id}"

    if not container_id:
        raise RuntimeError("Meta did not return container ID: " + json.dumps(data))

    with open(video_path, "rb") as f:
        upload = requests.post(
            upload_uri,
            headers={
                "Authorization": f"OAuth {IG_TOKEN}",
                "offset": "0",
                "file_size": str(file_size),
                "Content-Type": "application/octet-stream",
            },
            data=f,
            timeout=300,
        )
    log(f"Upload: {upload.status_code} {upload.text}")
    upload.raise_for_status()

    for attempt in range(36):
        status_response = requests.get(
            f"{base}/{container_id}",
            params={"fields": "status_code,status", "access_token": IG_TOKEN},
            timeout=60,
        )
        status_response.raise_for_status()
        status = status_response.json()
        log(f"Processing attempt {attempt + 1}: {status}")
        if status.get("status_code") == "FINISHED":
            break
        if status.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError("Instagram processing error: " + str(status))
        time.sleep(10)
    else:
        raise TimeoutError("Instagram processing timed out")

    response = requests.post(
        f"{base}/{IG_ID}/media_publish",
        data={"creation_id": container_id, "access_token": IG_TOKEN},
        timeout=120,
    )
    log(f"Publish: {response.text}")
    response.raise_for_status()
    return response.json()


# =========================================================
# MAIN
# =========================================================

def main():
    log("=" * 50)
    log("THE CHRONO ARCHIVE — EXPLAINER BOT")
    log(f"GH_MODELS={bool(GH_TOKEN)} | GEMINI={bool(GEMINI_KEY)} | IG={bool(IG_ID and IG_TOKEN)} | DRY_RUN={DRY_RUN}")
    log("=" * 50)

    if not DRY_RUN and (not IG_ID or not IG_TOKEN):
        raise RuntimeError("Missing IG_USER_ID or IG_TOKEN.")

    topic = TOPIC or random.choice(TOPICS)
    log(f"Topic: {topic}")

    facts = research_topic(topic)
    episode = generate_episode(topic, facts)
    scenes = episode.get("scenes", [])[:6]
    if len(scenes) < 3:
        raise RuntimeError("Not enough scenes generated")

    title = episode.get("title", topic)
    caption = episode.get("caption", f"{title}\n\n#horology #watches #thechronoarchive")
    log(f"Episode: {title} ({len(scenes)} scenes)")

    video = render_all_scenes(scenes)
    if DRY_RUN:
        log("DRY_RUN=True — skipping Instagram publish.")
        return

    res = publish(video, caption)
    log(f"PUBLISHED REEL ID: {res.get('id')}")


if __name__ == "__main__":
    main()
