import asyncio
import json
import math
import os
import random
import subprocess
import textwrap
import time
from io import BytesIO

import edge_tts
import requests
from PIL import Image, ImageDraw, ImageFont

# =========================================================
# THE CHRONO ARCHIVE — AUTOMATIC REEL CREATOR
# =========================================================

IG_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
GH_TOKEN = os.getenv("GH_MODELS_TOKEN", "").strip()
PIXABAY_KEY = os.getenv("PIXABAY_API_KEY", "").strip()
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
            headers={"User-Agent": "ChronoArchiveReelBot/1.0"},
            timeout=30,
        )
        r.raise_for_status()
        results = r.json().get("query", {}).get("search", [])

        for item in results[:3]:
            title = item["title"]
            page = requests.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "prop": "extracts",
                    "explaintext": 1,
                    "exchars": 3500,
                    "titles": title,
                    "format": "json",
                },
                headers={"User-Agent": "ChronoArchiveReelBot/1.0"},
                timeout=30,
            )
            page.raise_for_status()
            pages = page.json().get("query", {}).get("pages", {})
            for p in pages.values():
                extract = p.get("extract", "")
                if extract:
                    chunks.append(extract)

    except Exception as e:
        log(f"Research fallback: {e}")

    return "\n\n".join(chunks)[:10000]


# =========================================================
# AI SCRIPT WRITER
# =========================================================

def build_prompt(topic, facts):
    return f"""
You are the creative director, researcher, and watch nerd for THE CHRONO ARCHIVE,
a sharp Instagram Reels horology series.

TOPIC:
{topic}

RESEARCH MATERIAL:
{facts[:8000]}

Write an engaging 30-45 second script with 5 to 6 scenes.
Rules:
- Open immediately with a surprising fact, hook, or myth-bust (never "welcome back" or "in today's video").
- Explain real watch mechanics, history, or design clearly without robotic textbook phrasing.
- Each scene's "narration" should be 10-18 natural spoken words.
- Each scene's "visual_query" MUST be 1-2 simple English words for Pixabay image search (e.g. "watch", "gears", "clock", "metal", "time").
- Each scene's "screen_text" must be punchy uppercase, max 5 words.
- End with a memorable takeaway.

Return ONLY valid JSON:
{{
  "title": "short 3-6 word title",
  "caption": "2-3 sentence caption with a real takeaway and hashtags",
  "scenes": [
    {{
      "narration": "spoken line",
      "visual_query": "watch",
      "screen_text": "SHORT PUNCHY TEXT"
    }}
  ]
}}"""


def call_github_models(prompt):
    if not GH_TOKEN:
        log("GH_MODELS_TOKEN is empty; skipping GitHub Models.")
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
                log(f"GitHub Models [{model}] HTTP {r.status_code}: {r.text[:200]}")
                continue
            data = r.json()
            raw = data["choices"][0]["message"]["content"]
            ep = clean_json(raw)
            if isinstance(ep, dict) and len(ep.get("scenes", [])) >= 4:
                log(f"AI script generated via GitHub Models [{model}].")
                return ep
        except Exception as e:
            log(f"GitHub Models [{model}] error: {e}")

    return None


def call_gemini(prompt):
    if not GEMINI_KEY:
        log("GEMINI_KEY is empty; skipping Gemini.")
        return None

    for model in ("gemini-3.8-flash", "gemini-2.5-flash", "gemini-2.0-flash"):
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
                timeout=90,
            )
            if r.status_code != 200 or not r.text.strip():
                log(f"Gemini [{model}] HTTP {r.status_code}: {r.text[:200]}")
                continue
            raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
            ep = clean_json(raw)
            if isinstance(ep, dict) and len(ep.get("scenes", [])) >= 4:
                log(f"AI script generated via Gemini [{model}].")
                return ep
        except Exception as e:
            log(f"Gemini [{model}] error: {e}")

    return None


def fallback_episode(topic, facts):
    clean_fact = " ".join((facts or "").split())[:160]
    return {
        "title": topic[:50],
        "caption": f"{topic} — inside The Chrono Archive.\n\n#watches #horology #watchcollector #watchfacts #mechanicalwatch",
        "scenes": [
            {"narration": f"Here is why {topic} still matters on a modern wrist.", "visual_query": "watch", "screen_text": "BUILT FOR SPEED"},
            {"narration": "Timing split intervals mechanically meant coupling precision gears with instant start-stop control.", "visual_query": "gears", "screen_text": "MEASURED SECONDS"},
            {"narration": "High-contrast dials and tachymeter scales turned every wrist glance into quick mental math.", "visual_query": "clock", "screen_text": "READ AT A GLANCE"},
            {"narration": "Every pusher click triggers cams and levers working together in fractions of a second.", "visual_query": "metal", "screen_text": "CAMS AND LEVERS"},
            {"narration": clean_fact if len(clean_fact) > 35 else "Reliability under vibration and heat separated serious instruments from ordinary timepieces.", "visual_query": "watch", "screen_text": "PROVEN UNDER PRESSURE"},
            {"narration": "Pure mechanics with zero battery—still ticking decades later.", "visual_query": "gears", "screen_text": "THE CHRONO ARCHIVE"},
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
    log("All AI providers failed; using researched fallback script.")
    return fallback_episode(topic, facts)


# =========================================================
# VISUAL SOURCES (PIXABAY IMAGES)
# =========================================================

def download_image(url):
    r = requests.get(
        url,
        timeout=45,
        headers={"User-Agent": "ChronoArchiveBot/1.0"},
    )
    r.raise_for_status()
    img = Image.open(BytesIO(r.content)).convert("RGB")
    if img.width < 400 or img.height < 300:
        raise ValueError(f"Image too small: {img.size}")
    return img


def pixabay_image(query, used_urls):
    if not PIXABAY_KEY:
        log("PIXABAY_API_KEY is empty; skipping Pixabay.")
        return None

    cleaned = " ".join((query or "watch").split()[:2]).strip() or "watch"
    candidates = [cleaned]
    words = [w for w in cleaned.lower().split() if len(w) > 2]
    if words:
        candidates.append(words[-1])
    for fallback_q in ("watch", "clock", "gears", "metal"):
        if fallback_q not in candidates:
            candidates.append(fallback_q)

    for q in candidates:
        try:
            r = requests.get(
                "https://pixabay.com/api/",
                params={
                    "key": PIXABAY_KEY,
                    "q": q,
                    "image_type": "photo",
                    "safesearch": "true",
                    "per_page": 20,
                },
                timeout=30,
            )
            if r.status_code != 200:
                log(f"Pixabay query='{q}' HTTP {r.status_code}: {r.text[:180]}")
                continue

            hits = r.json().get("hits", [])
            log(f"Pixabay query='{q}' -> {len(hits)} hits")
            random.shuffle(hits)

            for hit in hits:
                url = hit.get("largeImageURL") or hit.get("webformatURL")
                if not url or url in used_urls:
                    continue
                try:
                    img = download_image(url)
                    used_urls.add(url)
                    log(f"  Using Pixabay image ({img.width}x{img.height}) for query='{q}'")
                    return img
                except Exception as e:
                    log(f"  Pixabay image download failed ({url}): {e}")

        except Exception as e:
            log(f"Pixabay request failed for '{q}': {e}")

    return None


def fallback_art(query):
    log(f"Falling back to drawn watch art for query='{query}'")
    img = Image.new("RGB", (W, H), (14, 10, 7))
    d = ImageDraw.Draw(img)

    for _ in range(90):
        x = random.randint(0, W)
        y = random.randint(0, H)
        rad = random.randint(2, 14)
        d.ellipse((x - rad, y - rad, x + rad, y + rad), fill=(36, 26, 16))

    cx, cy = W // 2, H // 2
    d.ellipse((cx - 360, cy - 360, cx + 360, cy + 360), outline=(214, 168, 84), width=12)
    d.ellipse((cx - 280, cy - 280, cx + 280, cy + 280), outline=(132, 92, 36), width=5)

    for a in range(0, 360, 30):
        rad = math.radians(a)
        x1 = cx + int(310 * math.cos(rad))
        y1 = cy + int(310 * math.sin(rad))
        x2 = cx + int(345 * math.cos(rad))
        y2 = cy + int(345 * math.sin(rad))
        d.line((x1, y1, x2, y2), fill=(248, 220, 152), width=5)

    d.line((cx, cy, cx + 130, cy - 180), fill=(252, 247, 238), width=12)
    d.line((cx, cy, cx - 170, cy + 70), fill=(248, 220, 152), width=9)
    d.ellipse((cx - 16, cy - 16, cx + 16, cy + 16), fill=(214, 168, 84))
    return img


def get_visual(query, used_urls):
    img = pixabay_image(query, used_urls)
    if img:
        return img
    return fallback_art(query)


# =========================================================
# VISUAL DESIGN / TEXT
# =========================================================

def fit_background(img):
    img = img.convert("RGB")
    iw, ih = img.size
    scale = max(W / iw, H / ih)
    nw, nh = int(iw * scale), int(ih * scale)
    img = img.resize((nw, nh), Image.Resampling.LANCZOS)
    left = (nw - W) // 2
    top = (nh - H) // 2
    return img.crop((left, top, left + W, top + H))


def draw_overlay(img, screen_text, scene_number):
    img = fit_background(img).convert("RGBA")

    gradient = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gradient)
    for y in range(950, H):
        alpha = min(220, int((y - 950) * 0.23))
        gd.line((0, y, W, y), fill=(0, 0, 0, alpha))

    img = Image.alpha_composite(img, gradient)
    d = ImageDraw.Draw(img)

    brand_font = get_font(36)
    d.text(
        (60, 70),
        "THE CHRONO ARCHIVE",
        font=brand_font,
        fill=(225, 188, 120),
        stroke_width=2,
        stroke_fill=(0, 0, 0),
    )

    small_font = get_font(30)
    d.text(
        (60, 140),
        f"SCENE  /  {scene_number:02d}",
        font=small_font,
        fill=(235, 235, 235),
    )

    overlay_font = get_font(74)
    words = (screen_text or "").upper()
    lines = textwrap.wrap(words, width=20)[:3]
    y = 1440

    for line in lines:
        box = d.textbbox((0, 0), line, font=overlay_font, stroke_width=3)
        tw = box[2] - box[0]
        x = (W - tw) // 2
        d.text(
            (x, y),
            line,
            font=overlay_font,
            fill=(255, 255, 255),
            stroke_width=3,
            stroke_fill=(0, 0, 0),
        )
        y += 98

    return img.convert("RGB")


# =========================================================
# VOICE AND VIDEO
# =========================================================

async def make_voice(text, output):
    comm = edge_tts.Communicate(text=text, voice=VOICE, rate="+3%", pitch="+0Hz")
    await comm.save(output)


def audio_duration(path):
    out = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path,
    ])
    return float(out.decode().strip())


def render_scene(image_path, audio_path, output_path):
    dur = audio_duration(audio_path) + 0.25
    frames = max(60, int(dur * FPS))

    cmd([
        "ffmpeg", "-y",
        "-loop", "1",
        "-i", image_path,
        "-i", audio_path,
        "-vf",
        (
            f"scale=1200:2134,"
            f"zoompan=z='min(zoom+0.00035,1.12)':"
            f"d={frames}:s=1080x1920:fps={FPS},"
            f"format=yuv420p"
        ),
        "-r", str(FPS),
        "-t", str(dur),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "160k",
        "-shortest",
        output_path,
    ])


def render_all_scenes(scenes):
    clip_paths = []
    used_urls = set()
    pixabay_count = 0

    for i, scene in enumerate(scenes):
        log(f"Scene {i + 1}/{len(scenes)}")
        narration = (scene.get("narration") or "").strip()
        query = (scene.get("visual_query") or "watch").strip()
        screen_text = (scene.get("screen_text") or "").strip()

        if not narration:
            continue

        before_len = len(used_urls)
        image = get_visual(query, used_urls)
        if len(used_urls) > before_len:
            pixabay_count += 1

        image = draw_overlay(image, screen_text, i + 1)

        image_path = f"{WORK}/image_{i}.jpg"
        audio_path = f"{WORK}/audio_{i}.mp3"
        clip_path = f"{WORK}/scene_{i}.mp4"

        image.save(image_path, quality=94)
        asyncio.run(make_voice(narration, audio_path))
        render_scene(image_path, audio_path, clip_path)
        clip_paths.append(clip_path)

    log(f"Pixabay images used: {pixabay_count}/{len(clip_paths)} scenes")

    if len(clip_paths) < 4:
        raise RuntimeError("Not enough scenes rendered")

    concat_file = f"{WORK}/concat.txt"
    with open(concat_file, "w", encoding="utf-8") as f:
        for path in clip_paths:
            f.write("file '" + os.path.abspath(path) + "'\n")

    final_video = f"{WORK}/final_reel.mp4"
    cmd([
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", concat_file,
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-movflags", "+faststart",
        final_video,
    ])

    log(f"Final video: {final_video} ({audio_duration(final_video):.1f}s)")
    return final_video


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
    log("THE CHRONO ARCHIVE REEL BOT")
    log(
        f"Secrets -> GH_MODELS={bool(GH_TOKEN)} | GEMINI={bool(GEMINI_KEY)} | "
        f"PIXABAY={bool(PIXABAY_KEY)} | IG={bool(IG_ID and IG_TOKEN)} | DRY_RUN={DRY_RUN}"
    )
    log("=" * 50)

    if not DRY_RUN and (not IG_ID or not IG_TOKEN):
        raise RuntimeError("Missing IG_USER_ID or IG_TOKEN GitHub secret.")

    topic = TOPIC or random.choice(TOPICS)
    log(f"Chosen topic: {topic}")

    research = research_topic(topic)
    log(f"Research collected: {len(research)} chars")

    episode = generate_episode(topic, research)
    scenes = episode.get("scenes", [])[:7]

    if len(scenes) < 4:
        raise RuntimeError("AI created fewer than 4 scenes")

    title = episode.get("title", topic)
    caption = episode.get(
        "caption",
        f"{title}\n\n#watchmaking #horology #watches #thechronoarchive",
    )

    log(f"Episode: {title} ({len(scenes)} scenes)")
    video = render_all_scenes(scenes)

    if DRY_RUN:
        log("DRY_RUN enabled: skipping Instagram publish.")
        return

    result = publish(video, caption)
    log("=" * 50)
    log(f"SUCCESS — PUBLISHED REEL ID: {result.get('id')}")
    log("=" * 50)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log(f"FATAL ERROR: {e}")
        raise
