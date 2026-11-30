import os
import json
import math
import random
import time
import asyncio
import subprocess
import textwrap
import requests

from io import BytesIO
from PIL import Image, ImageDraw, ImageFont
import edge_tts

# =========================================================
# THE CHRONO ARCHIVE — AUTOMATIC REEL CREATOR
# =========================================================

IG_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
GH_TOKEN = os.getenv("GH_MODELS_TOKEN", "").strip()
PIXABAY_KEY = os.getenv("PIXABAY_API_KEY", "").strip()
TOPIC = os.getenv("TOPIC", "").strip()

GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v26.0").strip()
VOICE = "en-US-GuyNeural"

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
    "What actually happens when you wind a watch"
]

# =========================================================
# HELPERS
# =========================================================

def cmd(args):
    print("RUN:", " ".join(str(x) for x in args), flush=True)
    subprocess.run(args, check=True)

def get_font(size, bold=True):
    paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"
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
        text = text[start:end+1]
    return json.loads(text)

# =========================================================
# RESEARCH
# =========================================================

def research_topic(topic):
    print("Researching:", topic, flush=True)
    chunks = []

    try:
        r = requests.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": topic,
                "format": "json"
            },
            headers={"User-Agent": "ChronoArchiveReelBot/1.0"},
            timeout=30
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
                    "format": "json"
                },
                headers={"User-Agent": "ChronoArchiveReelBot/1.0"},
                timeout=30
            )
            page.raise_for_status()

            pages = page.json().get("query", {}).get("pages", {})
            for p in pages.values():
                extract = p.get("extract", "")
                if extract:
                    chunks.append(extract)

    except Exception as e:
        print("Research fallback:", e, flush=True)

    return "\n\n".join(chunks)[:10000]

# =========================================================
# AI SCRIPT WRITER
# =========================================================

def fallback_episode(topic, facts):
    clean_fact = " ".join((facts or "").split())[:220]
    return {
        "title": topic[:50],
        "caption": f"{topic} — inside The Chrono Archive.\n\n#watches #horology #watchcollector #watchfacts #mechanicalwatch",
        "scenes": [
            {
                "narration": f"Here is why {topic} changes how you look at what sits on your wrist.",
                "visual_query": "watch",
                "screen_text": "ZERO BATTERY MAGIC"
            },
            {
                "narration": "Every millimeter inside a mechanical movement has to earn its keep without wasting torque.",
                "visual_query": "gears",
                "screen_text": "TIGHTER TOLERANCES"
            },
            {
                "narration": "Thin cases force watchmakers to rethink bridges, barrels, and gear geometry from scratch.",
                "visual_query": "clock",
                "screen_text": "REBUILT FROM SCRATCH"
            },
            {
                "narration": "One slip in rigidity or friction can stall a movement that is barely thicker than a coin.",
                "visual_query": "watchmaker",
                "screen_text": "RAZOR-THIN PHYSICS"
            },
            {
                "narration": clean_fact[:140] if len(clean_fact) > 40 else "When physics gets pushed to the edge, simplicity is the hardest part to engineer.",
                "visual_query": "gears",
                "screen_text": "ENGINEERING AT THE LIMIT"
            },
            {
                "narration": "Real horology isn't about big numbers—it's about making tight spaces behave.",
                "visual_query": "watch",
                "screen_text": "THE CHRONO ARCHIVE"
            }
        ]
    }

def generate_episode(topic, facts):
    prompt = f"""
You are the creative director, researcher, comedy writer and watch expert
for THE CHRONO ARCHIVE, a watch-history Instagram documentary account.

TOPIC:
{topic}

RESEARCH MATERIAL:
{facts[:9000]}

Write a fascinating 35-55 second mini-documentary.

IMPORTANT STYLE:
- Sound like a real watch enthusiast talking to a friend.
- Be genuinely funny. Use clever jokes, unexpected comparisons and personality.
- Do NOT sound like a school presentation or AI.
- No "welcome back", "in today's video", or generic filler.
- No fake quotes or invented historical facts.
- Explain technical ideas so an ordinary person gets them.
- Use a compelling opening hook.
- Build a story, not a list of facts.
- Finish with a memorable punchline, twist, or payoff.
- Make every scene visually different.
- Keep narration natural and easy to say out loud.

Create 6 scenes.

Return ONLY valid JSON in this format:
{{
"title": "short title",
"caption": "caption and hashtags",
"scenes": [
 {{
 "narration": "spoken narration for this scene",
 "visual_query": "1-2 word image search query like watch, gears, clock, watchmaker",
 "screen_text": "short bold overlay, maximum 6 words"
 }}
]}}"""

    if GEMINI_KEY:
        for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                url = (
                    "https://generativelanguage.googleapis.com/v1beta/"
                    f"models/{model}:generateContent"
                )
                response = requests.post(
                    url,
                    params={"key": GEMINI_KEY},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {
                            "temperature": 0.9,
                            "responseMimeType": "application/json"
                        }
                    },
                    timeout=120
                )
                response.raise_for_status()
                result = response.json()
                raw = result["candidates"][0]["content"]["parts"][0]["text"]
                episode = clean_json(raw)
                if len(episode.get("scenes", [])) >= 4:
                    print(f"Script generated via Gemini ({model}).", flush=True)
                    return episode
            except Exception as e:
                print("Gemini model failed:", model, e, flush=True)
    else:
        print("GEMINI_KEY not set; skipping Gemini.", flush=True)

    if GH_TOKEN:
        for model in ("openai/gpt-4o-mini", "openai/gpt-4.1-mini", "meta/Llama-3.3-70B-Instruct"):
            try:
                response = requests.post(
                    "https://models.github.ai/inference/chat/completions",
                    headers={
                        "Authorization": "Bearer " + GH_TOKEN,
                        "Content-Type": "application/json"
                    },
                    json={
                        "model": model,
                        "temperature": 0.85,
                        "messages": [{"role": "user", "content": prompt}]
                    },
                    timeout=60
                )
                response.raise_for_status()
                raw = response.json()["choices"][0]["message"]["content"]
                episode = clean_json(raw)
                if len(episode.get("scenes", [])) >= 4:
                    print(f"Script generated via GitHub Models ({model}).", flush=True)
                    return episode
            except Exception as e:
                print("GitHub model failed:", model, e, flush=True)
    else:
        print("GH_MODELS_TOKEN not set; skipping GitHub Models.", flush=True)

    print("Using built-in researched fallback script.", flush=True)
    return fallback_episode(topic, facts)

# =========================================================
# VISUAL SOURCES
# =========================================================

def download_image(url):
    r = requests.get(url, timeout=45, headers={
        "User-Agent": "ChronoArchiveBot/1.0"
    })
    r.raise_for_status()
    img = Image.open(BytesIO(r.content)).convert("RGB")
    return img

def pixabay_image(query):
    if not PIXABAY_KEY:
        return None

    for q in (query, "watch", "clock", "gears"):
        try:
            r = requests.get(
                "https://pixabay.com/api/",
                params={
                    "key": PIXABAY_KEY,
                    "q": q,
                    "image_type": "photo",
                    "safesearch": "true",
                    "per_page": 20
                },
                timeout=30
            )
            r.raise_for_status()

            hits = r.json().get("hits", [])
            if not hits:
                continue

            hit = random.choice(hits)
            url = hit.get("largeImageURL") or hit.get("webformatURL")
            if url:
                return download_image(url)

        except Exception as e:
            print(f"Pixabay failed ({q}):", e, flush=True)

    return None

def commons_image(query):
    try:
        r = requests.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": query,
                "gsrnamespace": 6,
                "gsrlimit": 12,
                "prop": "imageinfo",
                "iiprop": "url",
                "iiurlwidth": 1200,
                "format": "json"
            },
            headers={"User-Agent": "ChronoArchiveBot/1.0"},
            timeout=30
        )
        r.raise_for_status()

        pages = list(r.json().get("query", {}).get("pages", {}).values())
        valid = [p for p in pages if p.get("imageinfo")]

        if not valid:
            return None

        p = random.choice(valid)
        info = p["imageinfo"][0]
        url = info.get("thumburl") or info.get("url")

        if url:
            return download_image(url)

    except Exception as e:
        print("Wikimedia failed:", e, flush=True)

    return None

def fallback_art(query):
    img = Image.new("RGB", (W, H), (11, 15, 22))
    d = ImageDraw.Draw(img)

    for _ in range(110):
        x = random.randint(0, W)
        y = random.randint(0, H)
        rad = random.randint(2, 16)
        d.ellipse(
            (x-rad, y-rad, x+rad, y+rad),
            fill=(random.randint(20, 48), 35, 40)
        )

    cx, cy = W//2, H//2
    d.ellipse((cx-360, cy-360, cx+360, cy+360),
              outline=(190, 145, 65), width=12)
    d.ellipse((cx-280, cy-280, cx+280, cy+280),
              outline=(100, 120, 130), width=5)

    for a in range(0, 360, 30):
        rad = math.radians(a)
        x1 = cx + int(310*math.cos(rad))
        y1 = cy + int(310*math.sin(rad))
        x2 = cx + int(340*math.cos(rad))
        y2 = cy + int(340*math.sin(rad))
        d.line((x1, y1, x2, y2), fill=(200, 170, 100), width=5)

    d.line((cx, cy, cx+130, cy-180), fill=(225, 220, 205), width=12)
    d.line((cx, cy, cx-170, cy+70), fill=(225, 220, 205), width=9)
    d.ellipse((cx-15, cy-15, cx+15, cy+15), fill=(220, 180, 100))

    return img

def get_visual(query):
    img = pixabay_image(query)
    if img:
        return img

    img = commons_image(query)
    if img:
        return img

    return fallback_art(query)

# =========================================================
# VISUAL DESIGN / TEXT
# =========================================================

def fit_background(img):
    img = img.convert("RGB")
    iw, ih = img.size
    scale = max(W/iw, H/ih)
    nw, nh = int(iw*scale), int(ih*scale)
    img = img.resize((nw, nh))
    left = (nw-W)//2
    top = (nh-H)//2
    return img.crop((left, top, left+W, top+H))

def draw_overlay(img, screen_text, scene_number):
    img = fit_background(img).convert("RGBA")

    gradient = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(gradient)

    for y in range(900, H):
        alpha = min(220, int((y-900)*0.24))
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
        stroke_fill=(0, 0, 0)
    )

    small_font = get_font(30)
    d.text(
        (60, 140),
        f"EPISODE  /  {scene_number:02d}",
        font=small_font,
        fill=(230, 230, 230)
    )

    overlay_font = get_font(76)
    words = (screen_text or "").upper()
    lines = textwrap.wrap(words, width=20)[:3]
    y = 1440

    for line in lines:
        box = d.textbbox((0, 0), line, font=overlay_font, stroke_width=3)
        tw = box[2]-box[0]
        x = (W-tw)//2

        d.text(
            (x, y),
            line,
            font=overlay_font,
            fill=(255, 255, 255),
            stroke_width=3,
            stroke_fill=(0, 0, 0)
        )
        y += 100

    return img.convert("RGB")

# =========================================================
# VOICE AND VIDEO
# =========================================================

async def make_voice(text, output):
    communicate = edge_tts.Communicate(
        text=text,
        voice=VOICE,
        rate="+3%",
        pitch="+0Hz"
    )
    await communicate.save(output)

def audio_duration(path):
    result = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        path
    ])
    return float(result.decode().strip())

def render_scene(image_path, audio_path, output_path):
    duration = audio_duration(audio_path) + 0.25
    frames = max(60, int(duration*FPS))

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
        "-t", str(duration),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "23",
        "-c:a", "aac",
        "-b:a", "160k",
        "-shortest",
        output_path
    ])

    return duration

def render_all_scenes(scenes):
    clip_paths = []

    for i, scene in enumerate(scenes):
        print(f"Scene {i+1}/{len(scenes)}", flush=True)

        narration = scene.get("narration", "").strip()
        query = scene.get("visual_query", "watch")
        screen_text = scene.get("screen_text", "")

        if not narration:
            continue

        image = get_visual(query)
        image = draw_overlay(image, screen_text, i+1)

        image_path = f"{WORK}/image_{i}.jpg"
        audio_path = f"{WORK}/audio_{i}.mp3"
        clip_path = f"{WORK}/scene_{i}.mp4"

        image.save(image_path, quality=94)

        asyncio.run(make_voice(narration, audio_path))
        render_scene(image_path, audio_path, clip_path)

        clip_paths.append(clip_path)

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
        final_video
    ])

    print("Final video:", final_video, flush=True)
    print("Video length:", audio_duration(final_video), flush=True)
    return final_video

# =========================================================
# INSTAGRAM REEL UPLOAD
# =========================================================

def publish(video_path, caption):
    if not IG_ID or not IG_TOKEN:
        raise RuntimeError("Instagram credentials missing")

    base = f"https://graph.facebook.com/{GRAPH_VERSION}"
    file_size = os.path.getsize(video_path)

    r = requests.post(
        f"{base}/{IG_ID}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN
        },
        timeout=90
    )

    print("Create container:", r.text, flush=True)
    r.raise_for_status()

    data = r.json()
    container_id = data.get("id")
    upload_uri = data.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{container_id}"

    if not container_id:
        raise RuntimeError(
            "Meta did not return upload container ID: "
            + json.dumps(data)
        )

    with open(video_path, "rb") as f:
        upload = requests.post(
            upload_uri,
            headers={
                "Authorization": f"OAuth {IG_TOKEN}",
                "offset": "0",
                "file_size": str(file_size),
                "Content-Type": "application/octet-stream"
            },
            data=f,
            timeout=300
        )

    print("Upload:", upload.status_code, upload.text, flush=True)
    upload.raise_for_status()

    for attempt in range(36):
        status_response = requests.get(
            f"{base}/{container_id}",
            params={
                "fields": "status_code,status",
                "access_token": IG_TOKEN
            },
            timeout=60
        )

        status_response.raise_for_status()
        status = status_response.json()

        print(f"Processing attempt {attempt+1}:", status, flush=True)

        if status.get("status_code") == "FINISHED":
            break

        if status.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError("Instagram processing error: " + str(status))

        time.sleep(10)

    else:
        raise TimeoutError("Instagram processing timed out")

    response = requests.post(
        f"{base}/{IG_ID}/media_publish",
        data={
            "creation_id": container_id,
            "access_token": IG_TOKEN
        },
        timeout=120
    )

    print("Publish:", response.text, flush=True)
    response.raise_for_status()

    return response.json()

# =========================================================
# MAIN
# =========================================================

def main():
    print("="*50, flush=True)
    print("THE CHRONO ARCHIVE REEL BOT", flush=True)
    print("="*50, flush=True)

    topic = TOPIC or random.choice(TOPICS)
    print("Chosen topic:", topic, flush=True)

    research = research_topic(topic)
    print("Research collected:", len(research), "characters", flush=True)

    episode = generate_episode(topic, research)
    scenes = episode.get("scenes", [])[:7]

    if len(scenes) < 4:
        raise RuntimeError("AI created fewer than 4 scenes")

    title = episode.get("title", topic)
    caption = episode.get(
        "caption",
        f"{title}\n\n#watchmaking #horology #watches #thechronoarchive"
    )

    print("Episode:", title, flush=True)
    print("Scenes:", len(scenes), flush=True)

    video = render_all_scenes(scenes)

    print("Publishing Reel...", flush=True)
    result = publish(video, caption)

    print("="*50, flush=True)
    print("SUCCESS — REEL PUBLISHED", flush=True)
    print("Instagram media ID:", result.get("id"), flush=True)
    print("="*50, flush=True)

if __name__ == "__main__":
    main()
