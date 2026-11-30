# ================================================================
# THE CHRONO ARCHIVE
# Research-first watchmaking documentary Reels generator
# ================================================================
# Features:
# - Fresh story discovery from RSS feeds
# - AI research/scriptwriting via Gemini or GitHub Models
# - Four unique documentary scenes
# - Scene-specific real watch image searching
# - Wikimedia Commons prioritized over stock imagery
# - Pixabay relevance scoring
# - No generic unrelated stock video
# - Ken Burns photo motion
# - Dynamic captions, progress HUD, narration and audio
# - Instagram Reels publishing
#
# Python: 3.11+
# System dependency: ffmpeg + ffprobe
#
# Required packages:
# pip install requests pillow edge-tts
# ================================================================

import asyncio
import json
import math
import os
import random
import re
import subprocess
import tempfile
import time
import textwrap
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import urlparse

import edge_tts
import requests
from PIL import Image, ImageDraw, ImageFont, ImageEnhance


# ========================= CONFIG =========================

W, H, FPS = 1080, 1920, 30

IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()

GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
GH_TOKEN = os.getenv("GH_MODELS_TOKEN", "").strip()

PIXABAY_KEY = os.getenv("PIXABAY_API_KEY", "").strip()

VOICE = os.getenv("VOICE_NAME", "en-US-AndrewNeural").strip()
VOICE_RATE = os.getenv("VOICE_RATE", "+3%").strip()

DRY_RUN = os.getenv("DRY_RUN", "").lower() in ("1", "true", "yes")
ENABLE_SFX = os.getenv("ENABLE_SFX", "true").lower() in ("1", "true", "yes")

OUT_MP4 = Path(os.getenv("OUTPUT_PATH", "output_reel.mp4"))
STORY_FILE = Path("storyboard.json")
STORYBOARD_IMAGE = Path("storyboard_sheet.png")

MAX_SCENES = 4
TARGET_WORDS = 115

REQUEST_TIMEOUT = 25

HEADERS = {
    "User-Agent": "TheChronoArchive/5.0 (documentary visual research bot)"
}

# ================================================================
# FRESH TOPIC SOURCES
# ================================================================

RSS_FEEDS = [
    "https://www.fratellowatches.com/feed/",
    "https://wornandwound.com/feed/",
    "https://www.watchtime.com/feed/",
    "https://monochrome-watches.com/feed/",
    "https://www.ablogtowatch.com/feed/",
    "https://www.hodinkee.com/feed",
]

FALLBACK_TOPICS = [
    "How the Rolex Daytona became one of the most wanted watches on Earth",
    "The quartz crisis and the moment mechanical watchmaking nearly disappeared",
    "George Daniels and the invention that changed watch escapements",
    "How the Omega Speedmaster became part of the Apollo missions",
    "The bizarre story behind the Casio G-Shock",
    "Why the world's thinnest mechanical watches are engineering nightmares",
    "The history of the automatic chronograph race",
    "How Rolex developed the Submariner",
    "Why the tourbillon was invented and what it really does",
    "The strange history of the watch industry's most famous rivalries",
    "How a tiny spring can determine whether a watch gains or loses time",
    "The story behind the first wristwatches",
    "Why luxury watches can cost more than a house",
    "How watchmakers test watches before they reach your wrist",
    "The invention of the co-axial escapement",
]

# ================================================================
# WATCH IMAGE RESEARCH
# ================================================================

WATCH_TERMS = {
    "watch", "watches", "watchmaking", "watchmaker", "wristwatch",
    "timepiece", "horology", "chronograph", "watch movement",
    "watch dial", "watch case", "watch repair", "watch collector",
    "pocket watch", "clock", "tourbillon", "escapement", "caliber",
    "calibre", "mainspring", "balance wheel", "balance spring",
    "quartz watch", "automatic watch", "mechanical watch",
    "rolex", "omega", "seiko", "patek", "cartier", "casio",
    "longines", "zenith", "tudor", "iwc", "tag heuer",
    "audemars", "breguet", "vacheron", "blancpain",
    "speedmaster", "daytona", "submariner", "g-shock",
}

BAD_TERMS = {
    "ferris wheel", "amusement park", "theme park", "carnival ride",
    "bicycle wheel", "car wheel", "steering wheel", "tractor wheel",
    "airplane wheel", "train wheel", "railway wheel", "tire", "tyre",
    "traffic", "bike wheel",
}

WATCH_GENERIC_QUERIES = [
    "vintage mechanical wristwatch",
    "watchmaker working on mechanical watch",
    "mechanical watch movement macro",
    "vintage chronograph wristwatch",
    "watch dial macro photography",
]

# ================================================================
# HTTP SESSION
# ================================================================

SESSION = requests.Session()
SESSION.headers.update(HEADERS)


def safe_get(url, **kwargs):
    kwargs.setdefault("timeout", REQUEST_TIMEOUT)
    kwargs.setdefault("headers", HEADERS)
    return SESSION.get(url, **kwargs)


# ================================================================
# UTILITIES
# ================================================================

def log(msg):
    print(f"[ChronoArchive] {msg}", flush=True)


def run(cmd, timeout=180):
    subprocess.run(
        cmd,
        check=True,
        timeout=timeout,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
    )


def clean_text(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def safe_filename(s):
    s = re.sub(r"[^a-zA-Z0-9_-]+", "_", s)
    return s[:80]


def json_from_text(txt):
    if not txt:
        return None

    txt = txt.strip()
    txt = re.sub(r"^```(?:json)?", "", txt)
    txt = re.sub(r"```$", "", txt).strip()

    start = txt.find("{")
    end = txt.rfind("}")

    if start < 0 or end <= start:
        return None

    try:
        return json.loads(txt[start:end + 1])
    except Exception:
        return None


def _relevance_score(text, query="", topic=""):
    text = (text or "").lower()
    query = (query or "").lower()
    topic = (topic or "").lower()

    if any(term in text for term in BAD_TERMS):
        return -100

    score = 0

    for term in WATCH_TERMS:
        if term in text:
            score += 2

    for word in re.findall(r"[a-z0-9]+", query):
        if len(word) >= 4 and word in text:
            score += 5

    for word in re.findall(r"[a-z0-9]+", topic):
        if len(word) >= 5 and word in text:
            score += 2

    return score


# ================================================================
# FRESH TOPIC DISCOVERY
# ================================================================

def fetch_recent_headlines():
    headlines = []
    cutoff = time.time() - (60 * 60 * 24 * 45)

    for feed_url in RSS_FEEDS:
        try:
            r = safe_get(feed_url, timeout=20)
            if not r.ok:
                continue

            root = ET.fromstring(r.content)

            for item in root.findall(".//item"):
                title = clean_text(item.findtext("title"))
                link = clean_text(item.findtext("link"))
                pubdate = clean_text(item.findtext("pubDate"))
                description = clean_text(item.findtext("description"))

                if not title:
                    continue

                if any(bad in title.lower() for bad in BAD_TERMS):
                    continue

                headlines.append({
                    "title": title,
                    "link": link,
                    "date": pubdate,
                    "description": description[:500],
                })

        except Exception as e:
            log(f"RSS error {urlparse(feed_url).netloc}: {e}")

    # Deduplicate headline titles.
    unique = {}
    for h in headlines:
        key = h["title"].lower()
        unique[key] = h

    return list(unique.values())


def discover_topic():
    headlines = fetch_recent_headlines()

    if headlines:
        log(f"Found {len(headlines)} recent watch headlines")
    else:
        log("No RSS headlines found; using AI topic selection/fallback.")

    if os.getenv("TOPIC", "").strip():
        return os.getenv("TOPIC").strip(), headlines

    if not headlines:
        return random.choice(FALLBACK_TOPICS), headlines

    # Ask AI to choose an actual story angle, not merely rewrite a headline.
    data = ask_ai(
        f"""
You are a documentary researcher for a watchmaking history channel.

Choose ONE excellent Instagram Reel topic.

Use these recent watch-related headlines as research leads:
{json.dumps(headlines[:50], indent=2)}

Choose a topic that:
- Has a specific interesting story
- Has a strong visual potential
- Has an actual watch, person, brand, invention, event or controversy
- Is not generic "top watches" content
- Is not a duplicate of a common shallow topic
- Can be explained accurately in a short documentary
- Is entertaining and surprising

Do not invent news.
A headline can be used as a lead, not as proof.

Return JSON:
{{
  "topic": "specific documentary story",
  "reason": "why this story is worth telling"
}}
"""
    )

    if isinstance(data, dict) and data.get("topic"):
        return clean_text(data["topic"]), headlines

    return random.choice(FALLBACK_TOPICS), headlines


# ================================================================
# AI
# ================================================================

def ask_ai(prompt):
    if GEMINI_KEY:
        for model in (
            "gemini-2.5-flash",
            "gemini-2.0-flash",
        ):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": GEMINI_KEY},
                    json={
                        "contents": [{
                            "parts": [{"text": prompt}]
                        }],
                        "generationConfig": {
                            "responseMimeType": "application/json",
                            "temperature": 0.8,
                        },
                    },
                    timeout=40,
                )

                if r.ok:
                    txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    parsed = json_from_text(txt)
                    if parsed:
                        log(f"AI used: {model}")
                        return parsed

                else:
                    log(f"Gemini {model}: HTTP {r.status_code}")

            except Exception as e:
                log(f"Gemini error: {e}")

    if GH_TOKEN:
        for model in (
            "openai/gpt-4o-mini",
            "openai/gpt-4.1-mini",
        ):
            try:
                r = requests.post(
                    "https://models.github.ai/inference/chat/completions",
                    headers={
                        "Authorization": f"Bearer {GH_TOKEN}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": model,
                        "messages": [{"role": "user", "content": prompt}],
                        "temperature": 0.8,
                    },
                    timeout=40,
                )

                if r.ok:
                    txt = r.json()["choices"][0]["message"]["content"]
                    parsed = json_from_text(txt)
                    if parsed:
                        log(f"AI used: {model}")
                        return parsed

                else:
                    log(f"GitHub model {model}: HTTP {r.status_code}")

            except Exception as e:
                log(f"GitHub Models error: {e}")

    return None


# ================================================================
# RESEARCH + SCRIPT
# ================================================================

def get_script_and_plan(topic, headlines):
    research_context = json.dumps(headlines[:30], indent=2)

    prompt = f"""
You are the researcher, documentary writer, fact-checker, visual researcher,
and creative director for THE CHRONO ARCHIVE.

DOCUMENTARY SUBJECT:
{topic}

RECENT WATCH INDUSTRY RESEARCH LEADS:
{research_context}

Write a fascinating 4-scene Instagram Reel documentary.

REQUIREMENTS:

1. Each scene must introduce a new fact, development, or consequence.
2. No repeated information between scenes.
3. Never fabricate dates, quotes, historical events, specifications,
   people, sales, records or claims.
4. Distinguish fact from legend.
5. If a detail cannot be confidently stated, leave it out.
6. Hook immediately. Do not begin with "Did you know?"
7. Make the narration sound like a real, witty documentary host.
8. Clever humor is welcome. Forced jokes are not.
9. Use natural conversational language.
10. Approximately {TARGET_WORDS} total spoken words.
11. Make the story easy to understand even for someone who knows
    nothing about watches.
12. End with a genuinely satisfying final thought.
13. Each scene must have its OWN visual search query.
14. Search queries must be about specific objects, people, events,
    models, inventions, places or documented historical visuals.
15. Do not reuse the same visual query in multiple scenes.
16. Never use generic query strings such as "watch gears" if a
    specific historical subject is available.

GOOD visual query examples:
- "1969 Seiko Astron quartz watch"
- "Apollo 11 Omega Speedmaster NASA"
- "George Daniels watchmaker portrait"
- "Casio DW 5000C original G Shock"
- "Paul Newman Rolex Daytona vintage"
- "Swiss watch factory 1970s"

For every scene, return:
- tag: short uppercase editorial label
- narration: 1-3 spoken sentences
- query: specific real visual subject
- alternate_queries: 2 more specific image searches
- fact: the main fact in that scene

Return JSON only:
{{
  "hook_title": "SHORT TITLE",
  "caption": "Instagram caption with hashtags",
  "scenes": [
    {{
      "tag": "THE HOOK",
      "narration": "...",
      "fact": "...",
      "query": "...",
      "alternate_queries": ["...", "..."]
    }},
    {{
      "tag": "THE SHIFT",
      "narration": "...",
      "fact": "...",
      "query": "...",
      "alternate_queries": ["...", "..."]
    }},
    {{
      "tag": "THE PROOF",
      "narration": "...",
      "fact": "...",
      "query": "...",
      "alternate_queries": ["...", "..."]
    }},
    {{
      "tag": "THE PAYOFF",
      "narration": "...",
      "fact": "...",
      "query": "...",
      "alternate_queries": ["...", "..."]
    }}
  ]
}}
"""

    data = ask_ai(prompt)

    if (
        isinstance(data, dict)
        and isinstance(data.get("scenes"), list)
        and len(data["scenes"]) >= 4
    ):
        scenes = data["scenes"][:4]

        # Normalize AI output.
        for i, scene in enumerate(scenes):
            scene["tag"] = clean_text(scene.get("tag")) or f"PART {i + 1}"
            scene["narration"] = clean_text(scene.get("narration"))
            scene["query"] = clean_text(scene.get("query"))
            scene["alternate_queries"] = scene.get("alternate_queries") or []
            scene["fact"] = clean_text(scene.get("fact"))

            if not scene["query"]:
                scene["query"] = topic

            scene["alternate_queries"] = [
                clean_text(x) for x in scene["alternate_queries"][:2]
            ]

        return data

    log("AI script failed; using fallback script.")

    return {
        "hook_title": "WATCH HISTORY",
        "caption": f"{topic} #horology #watches #watchmaking",
        "scenes": [
            {
                "tag": "THE HOOK",
                "narration": f"There is a surprising story behind {topic}. And it gets stranger the closer you look.",
                "query": topic,
                "alternate_queries": [topic + " vintage", topic + " historical"],
                "fact": topic,
            },
            {
                "tag": "THE SHIFT",
                "narration": "The turning point wasn't just about a watch. It was about the people, technology, and decisions behind it.",
                "query": topic + " history",
                "alternate_queries": [topic + " watchmaker", topic + " watch model"],
                "fact": topic,
            },
            {
                "tag": "THE PROOF",
                "narration": "The details are what make the story remarkable. In watchmaking, tiny changes can create enormous consequences.",
                "query": topic + " watch movement",
                "alternate_queries": [topic + " mechanism", topic + " vintage watch"],
                "fact": topic,
            },
            {
                "tag": "THE PAYOFF",
                "narration": "And that's why this story still matters. In an industry obsessed with seconds, history is anything but small.",
                "query": topic + " watch closeup",
                "alternate_queries": [topic + " horology", topic + " watchmaking"],
                "fact": topic,
            },
        ],
    }


# ================================================================
# FONTS
# ================================================================

def _font(size, bold=True):
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
            "/Library/Fonts/Arial Bold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
            "/Library/Fonts/Arial.ttf",
        ]
    )

    for fp in candidates:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except Exception:
                pass

    return ImageFont.load_default()


def _wrap_lines(draw, text, font, max_w, max_lines=3):
    words = clean_text(text).split()
    lines = []
    cur = ""

    for word in words:
        test = f"{cur} {word}".strip()

        if draw.textbbox((0, 0), test, font=font)[2] <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)

            cur = word

            if len(lines) >= max_lines:
                break

    if cur and len(lines) < max_lines:
        lines.append(cur)

    return lines


# ================================================================
# IMAGE RESEARCH
# ================================================================

def download_image(url, output_path, minimum_bytes=15000):
    try:
        r = requests.get(url, headers=HEADERS, timeout=30)

        if not r.ok or len(r.content) < minimum_bytes:
            return False

        tmp = output_path.with_suffix(".download")
        tmp.write_bytes(r.content)

        try:
            with Image.open(tmp) as im:
                im.convert("RGB").save(
                    output_path,
                    "JPEG",
                    quality=95,
                )
        finally:
            tmp.unlink(missing_ok=True)

        return True

    except Exception as e:
        log(f"Image download failed: {e}")
        return False


def commons_search_queries(scene):
    queries = [scene.get("query", "")]

    queries.extend(scene.get("alternate_queries", []))

    # Topic-specific queries only.
    if scene.get("fact"):
        queries.append(scene["fact"])

    return list(dict.fromkeys(
        clean_text(q) for q in queries if clean_text(q)
    ))


def _fetch_commons_photo(scene, out_raw, used_urls):
    queries = commons_search_queries(scene)

    for q in queries:
        log(f"Commons image search: {q}")

        try:
            r = safe_get(
                "https://commons.wikimedia.org/w/api.php",
                params={
                    "action": "query",
                    "generator": "search",
                    "gsrsearch": q,
                    "gsrnamespace": 6,
                    "gsrlimit": 40,
                    "prop": "imageinfo",
                    "iiprop": "url|size|mime",
                    "iiurlwidth": 1600,
                    "format": "json",
                },
                timeout=25,
            )

            if not r.ok:
                continue

            pages = list(
                (r.json().get("query") or {}).get("pages", {}).values()
            )

            pages.sort(
                key=lambda p: _relevance_score(
                    p.get("title", ""),
                    query=q,
                    topic=scene.get("fact", ""),
                ),
                reverse=True,
            )

            for p in pages:
                title = p.get("title", "")
                info = (p.get("imageinfo") or [{}])[0]

                url = info.get("thumburl") or info.get("url")
                mime = (info.get("mime") or "").lower()
                width = int(info.get("width") or 0)
                height = int(info.get("height") or 0)

                if not url or url in used_urls:
                    continue

                if width < 600 or height < 400:
                    continue

                if mime not in ("image/jpeg", "image/png", "image/webp"):
                    continue

                # Relevance to scene-specific search is the primary ranking.
                score = _relevance_score(
                    title,
                    query=q,
                    topic=scene.get("fact", ""),
                )

                # Commons results may have descriptive but unusual titles.
                # Exact subject query results are allowed even when title
                # metadata doesn't contain generic "watch" terms.
                if score < 0:
                    continue

                if download_image(url, out_raw, 20000):
                    used_urls.add(url)
                    log(f"Commons image selected: {title}")
                    return True

        except Exception as e:
            log(f"Commons API error: {e}")

    return False


def _fetch_pixabay_photo(scene, out_raw, used_urls):
    if not PIXABAY_KEY:
        return False

    queries = commons_search_queries(scene)

    for q in queries:
        log(f"Pixabay image search: {q}")

        try:
            r = requests.get(
                "https://pixabay.com/api/",
                params={
                    "key": PIXABAY_KEY,
                    "q": q,
                    "image_type": "photo",
                    "safesearch": "true",
                    "per_page": 30,
                    "order": "popular",
                },
                timeout=20,
            )

            if not r.ok:
                continue

            hits = r.json().get("hits", [])

            hits.sort(
                key=lambda h: _relevance_score(
                    h.get("tags", ""),
                    query=q,
                    topic=scene.get("fact", ""),
                ),
                reverse=True,
            )

            for h in hits:
                tags = h.get("tags", "")
                url = h.get("largeImageURL") or h.get("webformatURL")

                if not url or url in used_urls:
                    continue

                score = _relevance_score(
                    tags,
                    query=q,
                    topic=scene.get("fact", ""),
                )

                if score < 0:
                    continue

                if download_image(url, out_raw, 20000):
                    used_urls.add(url)
                    log(f"Pixabay image selected: {tags}")
                    return True

        except Exception as e:
            log(f"Pixabay API error: {e}")

    return False


def find_scene_photo(scene, out_raw, used_urls):
    # Try specific historical/subject imagery first.
    if _fetch_commons_photo(scene, out_raw, used_urls):
        return True

    # Stock imagery is secondary.
    if _fetch_pixabay_photo(scene, out_raw, used_urls):
        return True

    return False


# ================================================================
# FALLBACK VISUALS
# ================================================================

def _editorial_fallback_plate(scene_idx, tag, title, query, out_png):
    """
    Unique editorial graphic for each scene.
    This is deliberately NOT the same generic dial on every scene.
    """
    cw, ch = 1240, 2200

    im = Image.new("RGB", (cw, ch), (11, 13, 18))
    draw = ImageDraw.Draw(im)

    gold = (210, 172, 95)
    white = (240, 240, 235)
    muted = (90, 98, 110)

    random.seed(scene_idx * 987 + sum(ord(c) for c in query))

    # Unique composition per scene.
    for _ in range(40):
        x = random.randint(-100, cw + 100)
        y = random.randint(-100, ch + 100)
        radius = random.randint(10, 150)
        draw.ellipse(
            (x-radius, y-radius, x+radius, y+radius),
            outline=(24, 27, 34),
            width=2,
        )

    cx, cy = cw // 2, ch // 2

    # Decorative engineering lines.
    for deg in range(0, 360, 15):
        ang = math.radians(deg)
        r1 = 330
        r2 = 520 if deg % 45 == 0 else 470
        draw.line(
            (
                cx + r1 * math.cos(ang),
                cy + r1 * math.sin(ang),
                cx + r2 * math.cos(ang),
                cy + r2 * math.sin(ang),
            ),
            fill=gold if deg % 45 == 0 else muted,
            width=3 if deg % 45 == 0 else 1,
        )

    draw.ellipse(
        (cx-330, cy-330, cx+330, cy+330),
        outline=gold,
        width=4,
    )

    f_title = _font(78)
    f_small = _font(36, False)
    f_tag = _font(32)

    title_lines = _wrap_lines(draw, title.upper(), f_title, cw - 180, 3)
    y = 720

    for line in title_lines:
        bb = draw.textbbox((0, 0), line, font=f_title)
        draw.text(
            ((cw - (bb[2] - bb[0])) // 2, y),
            line,
            fill=white,
            font=f_title,
        )
        y += 100

    query_lines = _wrap_lines(draw, query.upper(), f_small, cw - 220, 3)
    y += 70

    for line in query_lines:
        bb = draw.textbbox((0, 0), line, font=f_small)
        draw.text(
            ((cw - (bb[2] - bb[0])) // 2, y),
            line,
            fill=gold,
            font=f_small,
        )
        y += 60

    tag = tag.upper()[:24]
    bb = draw.textbbox((0, 0), tag, font=f_tag)
    draw.text(
        ((cw - (bb[2] - bb[0])) // 2, ch - 320),
        tag,
        fill=gold,
        font=f_tag,
    )

    im.save(out_png)


# ================================================================
# IMAGE MOTION
# ================================================================

def _photo_motion_clip(raw_photo, scene_idx, tag, title, query, dur, out_mp4, work_dir):
    cw, ch = 1240, 2200
    plate = work_dir / f"plate_{scene_idx}.png"

    if raw_photo and raw_photo.exists():
        base = Image.new("RGB", (cw, ch), (11, 13, 18))

        with Image.open(raw_photo) as im:
            photo = im.convert("RGB")

            # Mild cinematic enhancement.
            photo = ImageEnhance.Contrast(photo).enhance(1.08)
            photo = ImageEnhance.Color(photo).enhance(0.92)

            scale = max(cw / photo.width, ch / photo.height)
            nw = max(1, int(photo.width * scale))
            nh = max(1, int(photo.height * scale))

            resized = photo.resize(
                (nw, nh),
                Image.Resampling.LANCZOS,
            )

            base.paste(
                resized,
                ((cw - nw) // 2, (ch - nh) // 2),
            )

        base.save(plate)

    else:
        _editorial_fallback_plate(
            scene_idx, tag, title, query, plate
        )

    pan_x = 90 if scene_idx % 2 == 0 else -90
    pan_y = -110 if scene_idx % 2 == 0 else 110

    cx0 = (cw - W) // 2 - pan_x // 2
    cy0 = (ch - H) // 2 - pan_y // 2

    vf = (
        f"crop={W}:{H}:"
        f"'{cx0}+({pan_x})*(t/{max(0.1,dur):.3f})':"
        f"'{cy0}+({pan_y})*(t/{max(0.1,dur):.3f})',"
        f"fps={FPS},format=yuv420p"
    )

    run(
        [
            "ffmpeg", "-y",
            "-loop", "1",
            "-t", f"{dur:.3f}",
            "-i", str(plate),
            "-vf", vf,
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "19",
            "-pix_fmt", "yuv420p",
            "-an",
            str(out_mp4),
        ],
        timeout=120,
    )


# ================================================================
# HUD
# ================================================================

def _render_hud_overlay(scene_idx, total_scenes, hook_title, scene, out_png):
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # Top vignette.
    for y in range(0, 360, 4):
        alpha = int(180 * (1 - y / 360) ** 1.4)
        draw.rectangle(
            (0, y, W, y + 4),
            fill=(8, 10, 14, alpha),
        )

    # Bottom vignette.
    for y in range(H - 450, H, 4):
        prog = (y - (H - 450)) / 450
        alpha = int(190 * prog)
        draw.rectangle(
            (0, y, W, y + 4),
            fill=(8, 10, 14, alpha),
        )

    gold = (210, 172, 95, 255)
    white = (230, 232, 236, 255)

    pad = 62
    top_y = 100

    f_tag = _font(24)
    f_title = _font(24)

    tag = (scene.get("tag") or f"PART {scene_idx+1}").upper()[:20]

    draw.rounded_rectangle(
        (pad, top_y, pad + 230, top_y + 48),
        radius=10,
        fill=(12, 14, 18, 190),
        outline=gold,
        width=2,
    )

    bb = draw.textbbox((0, 0), tag, font=f_tag)
    draw.text(
        (
            pad + 115 - (bb[2] - bb[0]) // 2,
            top_y + 9,
        ),
        tag,
        fill=gold,
        font=f_tag,
    )

    short_title = " ".join(hook_title.upper().split()[:5])
    lines = _wrap_lines(
        draw, short_title, f_title, W - 350, 1
    )

    if lines:
        bb = draw.textbbox((0, 0), lines[0], font=f_title)
        draw.text(
            (W - pad - (bb[2] - bb[0]), top_y + 10),
            lines[0],
            fill=white,
            font=f_title,
        )

    # Progress segments.
    bar_w = W - pad * 2
    gap = 12
    seg_w = (bar_w - gap * (total_scenes - 1)) // total_scenes
    bar_y = H - 130

    for idx in range(total_scenes):
        x = pad + idx * (seg_w + gap)
        fill = gold if idx <= scene_idx else (255, 255, 255, 65)

        draw.rounded_rectangle(
            (x, bar_y, x + seg_w, bar_y + 7),
            radius=3,
            fill=fill,
        )

    overlay.save(out_png)


# ================================================================
# CAPTIONS
# ================================================================

def _render_caption_png(text, out_png):
    img = Image.new("RGBA", (W, 360), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    font = _font(46)
    lines = _wrap_lines(draw, text, font, W - 120, 3)

    line_h = 64
    start_y = max(20, (360 - len(lines) * line_h) // 2)

    for i, line in enumerate(lines):
        bb = draw.textbbox((0, 0), line, font=font)
        tw = bb[2] - bb[0]
        th = bb[3] - bb[1]

        x = (W - tw) // 2
        y = start_y + i * line_h

        draw.rounded_rectangle(
            (x - 24, y - 10, x + tw + 24, y + th + 18),
            radius=14,
            fill=(8, 10, 14, 205),
        )

        draw.text(
            (x, y),
            line,
            fill=(255, 255, 255, 255),
            font=font,
            stroke_width=1,
            stroke_fill=(20, 20, 20, 255),
        )

    img.save(out_png)


# ================================================================
# SCENE VIDEO GENERATION
# ================================================================

def make_scene_clip(
    scene,
    scene_idx,
    total_scenes,
    hook_title,
    dur,
    out_mp4,
    used_urls,
    work_dir,
    topic,
):
    log(f"SCENE {scene_idx + 1}: {scene.get('tag')}")

    query = clean_text(scene.get("query") or topic)
    tag = clean_text(scene.get("tag") or f"PART {scene_idx+1}")

    raw_img = work_dir / f"photo_{scene_idx}.jpg"

    got_photo = find_scene_photo(
        scene,
        raw_img,
        used_urls,
    )

    if not got_photo:
        log(f"No relevant image found for: {query}")
        log("Using custom scene-specific editorial graphic.")

    bg_mp4 = work_dir / f"bg_{scene_idx}.mp4"

    _photo_motion_clip(
        raw_img if got_photo else None,
        scene_idx,
        tag,
        hook_title,
        query,
        dur,
        bg_mp4,
        work_dir,
    )

    hud_png = work_dir / f"hud_{scene_idx}.png"

    _render_hud_overlay(
        scene_idx,
        total_scenes,
        hook_title,
        scene,
        hud_png,
    )

    narration = clean_text(scene.get("narration"))
    words = narration.split()

    # Keep caption chunks natural and readable.
    chunk_size = 5
    chunks = [
        " ".join(words[i:i + chunk_size])
        for i in range(0, len(words), chunk_size)
    ]

    chunks = chunks or [narration]

    # Distribute captions according to words.
    total_words = max(1, len(words))
    caption_times = []
    current_time = 0.0

    for chunk in chunks:
        chunk_duration = dur * len(chunk.split()) / total_words
        caption_times.append((current_time, current_time + chunk_duration))
        current_time += chunk_duration

    inputs = [
        "-i", str(bg_mp4),
        "-loop", "1",
        "-t", f"{dur:.3f}",
        "-i", str(hud_png),
    ]

    filters = ["[0:v][1:v]overlay=0:0[v0]"]
    cur = "v0"

    for c_idx, chunk in enumerate(chunks):
        c_png = work_dir / f"caption_{scene_idx}_{c_idx}.png"
        _render_caption_png(chunk, c_png)

        start, end = caption_times[c_idx]
        in_idx = c_idx + 2
        nxt = f"v{in_idx}"

        inputs.extend([
            "-loop", "1",
            "-t", f"{dur:.3f}",
            "-i", str(c_png),
        ])

        filters.append(
            f"[{cur}][{in_idx}:v]"
            f"overlay=0:1300:"
            f"enable='between(t,{start:.3f},{end:.3f})'"
            f"[{nxt}]"
        )

        cur = nxt

    run(
        [
            "ffmpeg", "-y",
            *inputs,
            "-filter_complex", ";".join(filters),
            "-map", f"[{cur}]",
            "-t", f"{dur:.3f}",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "19",
            "-pix_fmt", "yuv420p",
            "-an",
            str(out_mp4),
        ],
        timeout=180,
    )

    return out_mp4


# ================================================================
# AUDIO
# ================================================================

async def tts_save(text, mp3):
    communicate = edge_tts.Communicate(
        text,
        VOICE,
        rate=VOICE_RATE,
        pitch="+0Hz",
    )
    await communicate.save(str(mp3))


def dur_of(path):
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=nw=1:nk=1",
            str(path),
        ],
        timeout=20,
    )

    return max(1.0, float(out.decode().strip()))


def make_audio_bed(dur, out_m4a):
    run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi",
            "-i", f"anoisesrc=d={dur:.3f}:c=brown:a=0.01",
            "-f", "lavfi",
            "-i", f"sine=frequency=480:duration={dur:.3f}:sample_rate=44100",
            "-filter_complex",
            (
                "[1:a]volume='0.012*gt(sin(2*PI*2*t),0.96)':eval=frame[tick];"
                "[0:a][tick]amix=inputs=2:duration=first[bed]"
            ),
            "-map", "[bed]",
            "-ar", "44100",
            "-ac", "2",
            "-c:a", "aac",
            "-b:a", "128k",
            str(out_m4a),
        ],
        timeout=90,
    )


# ================================================================
# STORYBOARD
# ================================================================

def save_storyboard_sheet(clips, out_png):
    thumbs = []

    with tempfile.TemporaryDirectory() as td:
        temp_dir = Path(td)

        for i, clip in enumerate(clips):
            frame = temp_dir / f"frame_{i}.png"

            run(
                [
                    "ffmpeg", "-y",
                    "-ss", "0.5",
                    "-i", str(clip),
                    "-frames:v", "1",
                    str(frame),
                ],
                timeout=30,
            )

            with Image.open(frame) as im:
                thumbs.append(
                    im.convert("RGB").resize(
                        (540, 960),
                        Image.Resampling.LANCZOS,
                    )
                )

    sheet = Image.new(
        "RGB",
        (1080, 1920),
        (12, 14, 18),
    )

    positions = [
        (0, 0),
        (540, 0),
        (0, 960),
        (540, 960),
    ]

    for im, pos in zip(thumbs[:4], positions):
        sheet.paste(im, pos)

    sheet.save(out_png, quality=95)


# ================================================================
# INSTAGRAM
# ================================================================

def post_ig(mp4, caption):
    if not IG_USER_ID or not IG_TOKEN:
        raise RuntimeError(
            "Missing Instagram credentials. "
            f"IG_USER_ID set={bool(IG_USER_ID)}, "
            f"IG_TOKEN set={bool(IG_TOKEN)}"
        )

    host = (
        "https://graph.instagram.com"
        if IG_TOKEN.startswith("IG")
        else "https://graph.facebook.com"
    )

    base = f"{host}/v24.0"

    log("Creating Instagram Reel container...")

    init_resp = requests.post(
        f"{base}/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
        timeout=60,
    )

    init_data = init_resp.json()

    if not init_resp.ok or "id" not in init_data or "uri" not in init_data:
        raise RuntimeError(
            f"Instagram container creation failed: {init_data}"
        )

    container_id = init_data["id"]
    upload_uri = init_data["uri"]

    log("Uploading video...")

    with open(mp4, "rb") as f:
        upload_resp = requests.post(
            upload_uri,
            headers={
                "Authorization": f"OAuth {IG_TOKEN}",
                "offset": "0",
                "file_size": str(mp4.stat().st_size),
                "Content-Type": "application/octet-stream",
            },
            data=f,
            timeout=300,
        )

    if not upload_resp.ok:
        raise RuntimeError(
            f"Instagram upload failed: {upload_resp.text}"
        )

    log("Waiting for Instagram video processing...")

    for attempt in range(36):
        status_resp = requests.get(
            f"{base}/{container_id}",
            params={
                "fields": "status_code,status",
                "access_token": IG_TOKEN,
            },
            timeout=30,
        )

        status = status_resp.json()
        code = status.get("status_code")

        log(f"Processing status: {code}")

        if code == "FINISHED":
            break

        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing error: {status}")

        time.sleep(8)

    else:
        raise RuntimeError("Instagram processing timed out.")

    log("Publishing Reel...")

    pub_resp = requests.post(
        f"{base}/{IG_USER_ID}/media_publish",
        data={
            "creation_id": container_id,
            "access_token": IG_TOKEN,
        },
        timeout=90,
    )

    pub_data = pub_resp.json()

    if not pub_resp.ok or "id" not in pub_data:
        raise RuntimeError(f"Instagram publishing failed: {pub_data}")

    log(f"SUCCESS — PUBLISHED MEDIA ID: {pub_data['id']}")


# ================================================================
# MAIN
# ================================================================

def main():
    log("=" * 60)
    log("THE CHRONO ARCHIVE — REEL GENERATOR")
    log("=" * 60)

    topic, headlines = discover_topic()

    log(f"SELECTED TOPIC: {topic}")

    plan = get_script_and_plan(topic, headlines)

    scenes = plan["scenes"][:MAX_SCENES]
    hook_title = clean_text(plan.get("hook_title") or topic)
    caption = clean_text(plan.get("caption") or topic)

    log(f"TITLE: {hook_title}")
    log(f"SCENES: {len(scenes)}")

    for i, scene in enumerate(scenes, 1):
        log(
            f"{i}. {scene.get('tag')} | "
            f"VISUAL: {scene.get('query')}"
        )
        log(f"   VO: {scene.get('narration')}")

    used_urls = set()

    with tempfile.TemporaryDirectory(prefix="chrono_") as td:
        work_dir = Path(td)

        video_clips = []
        audio_clips = []

        for i, scene in enumerate(scenes):
            log(f"BUILDING SCENE {i + 1}/{len(scenes)}")

            audio = work_dir / f"audio_{i}.mp3"

            asyncio.run(
                tts_save(
                    scene["narration"],
                    audio,
                )
            )

            scene_duration = dur_of(audio)

            video = work_dir / f"video_{i}.mp4"

            make_scene_clip(
                scene=scene,
                scene_idx=i,
                total_scenes=len(scenes),
                hook_title=hook_title,
                dur=scene_duration,
                out_mp4=video,
                used_urls=used_urls,
                work_dir=work_dir,
                topic=topic,
            )

            video_clips.append(video)
            audio_clips.append(audio)

        # Save research and script data.
        STORY_FILE.write_text(
            json.dumps(
                {
                    "topic": topic,
                    "hook_title": hook_title,
                    "caption": caption,
                    "headlines": headlines,
                    "plan": plan,
                },
                indent=2,
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

        if DRY_RUN:
            save_storyboard_sheet(
                video_clips,
                STORYBOARD_IMAGE,
            )

            log(f"Storyboard JSON saved: {STORY_FILE}")
            log(f"Storyboard image saved: {STORYBOARD_IMAGE}")

        # Video concat.
        v_list = work_dir / "videos.txt"

        v_list.write_text(
            "\n".join(
                f"file '{p.resolve()}'"
                for p in video_clips
            ),
            encoding="utf-8",
        )

        joined_video = work_dir / "joined_video.mp4"

        run(
            [
                "ffmpeg", "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", str(v_list),
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "19",
                "-pix_fmt", "yuv420p",
                str(joined_video),
            ],
            timeout=240,
        )

        # Audio concat.
        a_list = work_dir / "audio.txt"

        a_list.write_text(
            "\n".join(
                f"file '{p.resolve()}'"
                for p in audio_clips
            ),
            encoding="utf-8",
        )

        joined_voice = work_dir / "voice.m4a"

        run(
            [
                "ffmpeg", "-y",
                "-f", "concat",
                "-safe", "0",
                "-i", str(a_list),
                "-ar", "44100",
                "-ac", "2",
                "-c:a", "aac",
                "-b:a", "192k",
                str(joined_voice),
            ],
            timeout=180,
        )

        total_duration = dur_of(joined_voice)

        if ENABLE_SFX:
            bed = work_dir / "bed.m4a"

            make_audio_bed(
                total_duration,
                bed,
            )

            mixed_audio = work_dir / "mixed_audio.m4a"

            run(
                [
                    "ffmpeg", "-y",
                    "-i", str(joined_voice),
                    "-i", str(bed),
                    "-filter_complex",
                    (
                        "[0:a]volume=1.0[vo];"
                        "[1:a]volume=0.55[bd];"
                        "[vo][bd]amix=inputs=2:duration=first[aout]"
                    ),
                    "-map", "[aout]",
                    "-ar", "44100",
                    "-ac", "2",
                    "-c:a", "aac",
                    "-b:a", "192k",
                    str(mixed_audio),
                ],
                timeout=180,
            )

        else:
            mixed_audio = joined_voice

        log("Combining final video and audio...")

        run(
            [
                "ffmpeg", "-y",
                "-i", str(joined_video),
                "-i", str(mixed_audio),
                "-c:v", "copy",
                "-c:a", "aac",
                "-b:a", "192k",
                "-movflags", "+faststart",
                str(OUT_MP4),
            ],
            timeout=180,
        )

    log(f"VIDEO READY: {OUT_MP4}")
    log(f"VIDEO SIZE: {OUT_MP4.stat().st_size:,} bytes")

    if DRY_RUN:
        log("DRY_RUN enabled. Video generated; not posting.")
        return

    post_ig(
        OUT_MP4,
        caption,
    )

    log(f"POSTED TOPIC: {topic}")


if __name__ == "__main__":
    main()
