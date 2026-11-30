import asyncio
import json
import math
import os
import random
import re
import subprocess
import time
import textwrap
from datetime import datetime, timezone, timedelta
from io import BytesIO
from urllib.parse import quote

import edge_tts
import requests
import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageFilter

# ============================================================
# THE CHRONO ARCHIVE — AUTONOMOUS HOROLOGY DOCUMENTARY ENGINE
# ============================================================

IG_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
GH_TOKEN = os.getenv("GH_MODELS_TOKEN", "").strip()
PIXABAY_KEY = os.getenv("PIXABAY_API_KEY", "").strip()
TOPIC = os.getenv("TOPIC", "").strip()
GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v24.0").strip()
VOICE = os.getenv("VOICE_NAME", "en-US-GuyNeural").strip()
DRY_RUN = os.getenv("DRY_RUN", "").strip().lower() in ("1", "true", "yes")

W, H, FPS = 1080, 1920, 30
WORK = "work"
os.makedirs(WORK, exist_ok=True)

TIMEOUT = 35
UA = {"User-Agent": "TheChronoArchive/2.0 (documentary research bot)"}
SESSION = requests.Session()
SESSION.headers.update(UA)

# ============================================================
# RECENT TOPIC DISCOVERY — NO STATIC TOPIC ROTATION
# ============================================================

NEWS_SEARCHES = [
    "watchmaking horology watch industry news",
    "new watch releases independent watchmaker",
    "watch brand announcement complication",
    "watch industry auction record vintage watch",
    "watchmaking innovation movement technology",
    "watch restoration discovery historical watch",
    "Swiss watch industry recent news",
]

def get_recent_watch_stories():
    """Discover recent stories from multiple RSS feeds and search sources."""
    stories = []
    cutoff = datetime.now(timezone.utc) - timedelta(days=21)

    rss_feeds = [
        "https://news.google.com/rss/search?q=watchmaking+horology+when%3A21d&hl=en-CA&gl=CA&ceid=CA%3Aen",
        "https://news.google.com/rss/search?q=watch+industry+new+release+when%3A21d&hl=en-CA&gl=CA&ceid=CA%3Aen",
        "https://news.google.com/rss/search?q=independent+watchmaker+when%3A21d&hl=en-CA&gl=CA&ceid=CA%3Aen",
        "https://news.google.com/rss/search?q=mechanical+watch+innovation+when%3A21d&hl=en-CA&gl=CA&ceid=CA%3Aen",
    ]

    for feed in rss_feeds:
        try:
            r = SESSION.get(feed, timeout=TIMEOUT)
            r.raise_for_status()

            import xml.etree.ElementTree as ET
            root = ET.fromstring(r.content)

            for item in root.findall(".//item"):
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                pub = (item.findtext("pubDate") or "").strip()
                desc = (item.findtext("description") or "").strip()

                if not title or not link:
                    continue

                try:
                    from email.utils import parsedate_to_datetime
                    dt = parsedate_to_datetime(pub).astimezone(timezone.utc)
                except Exception:
                    dt = datetime.now(timezone.utc)

                if dt < cutoff:
                    continue

                clean_desc = re.sub(r"<[^>]+>", " ", desc)
                clean_desc = re.sub(r"\s+", " ", clean_desc).strip()

                stories.append({
                    "title": title,
                    "url": link,
                    "published": dt.isoformat(),
                    "description": clean_desc[:700],
                    "source": "Google News RSS",
                })
        except Exception as e:
            print(f"RSS discovery warning: {e}", flush=True)

    # Deduplicate by normalized title
    seen = set()
    unique = []
    for story in stories:
        key = re.sub(r"[^a-z0-9]", "", story["title"].lower())[:90]
        if key and key not in seen:
            seen.add(key)
            unique.append(story)

    unique.sort(key=lambda s: s["published"], reverse=True)
    print(f"Recent story candidates discovered: {len(unique)}", flush=True)
    return unique[:60]


# ============================================================
# RESEARCH — OPEN WEB ARTICLES + WIKIPEDIA
# ============================================================

def fetch_article_text(url):
    try:
        from bs4 import BeautifulSoup

        r = SESSION.get(url, timeout=TIMEOUT)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")

        for tag in soup(["script", "style", "nav", "footer", "header", "aside"]):
            tag.decompose()

        text = soup.get_text(" ", strip=True)
        return re.sub(r"\s+", " ", text)[:6000]
    except Exception as e:
        print(f"Article extraction skipped: {e}", flush=True)
        return ""


def research_story(story):
    parts = []
    parts.append(
        "NEWS STORY:\n"
        + story["title"]
        + "\nPublished: "
        + story["published"]
        + "\nURL: "
        + story["url"]
        + "\n"
        + story["description"]
    )

    article = fetch_article_text(story["url"])
    if article:
        parts.append("ARTICLE TEXT:\n" + article)

    # Wikipedia contextual research
    try:
        r = SESSION.get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": story["title"],
                "format": "json",
            },
            timeout=TIMEOUT,
        )
        r.raise_for_status()
        hits = r.json().get("query", {}).get("search", [])
        for hit in hits[:2]:
            p = SESSION.get(
                "https://en.wikipedia.org/w/api.php",
                params={
                    "action": "query",
                    "prop": "extracts",
                    "explaintext": 1,
                    "exchars": 2500,
                    "titles": hit["title"],
                    "format": "json",
                },
                timeout=TIMEOUT,
            )
            p.raise_for_status()
            pages = p.json().get("query", {}).get("pages", {})
            for page in pages.values():
                if page.get("extract"):
                    parts.append("HISTORICAL CONTEXT:\n" + page["extract"])
    except Exception as e:
        print(f"Wikipedia context unavailable: {e}", flush=True)

    return "\n\n".join(parts)[:12000]


# ============================================================
# AI PROVIDERS
# ============================================================

def clean_json(raw):
    raw = (raw or "").strip()
    raw = re.sub(r"```(?:json)?", "", raw).strip()
    start = raw.find("{")
    end = raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("AI response contained no JSON object")
    return json.loads(raw[start:end + 1])


def github_ai(prompt):
    if not GH_TOKEN:
        return None

    models = [
        os.getenv("MODEL", "openai/gpt-4o-mini").strip(),
        "openai/gpt-4.1-mini",
        "meta/Llama-3.3-70B-Instruct",
    ]

    for model in models:
        try:
            r = SESSION.post(
                "https://models.github.ai/inference/chat/completions",
                headers={
                    "Authorization": f"Bearer {GH_TOKEN}",
                    "Accept": "application/vnd.github+json",
                    "X-GitHub-Api-Version": "2022-11-28",
                    "Content-Type": "application/json",
                },
                json={
                    "model": model,
                    "temperature": 0.9,
                    "messages": [{"role": "user", "content": prompt}],
                },
                timeout=90,
            )
            if r.status_code != 200:
                print(f"GitHub Models {model}: HTTP {r.status_code} {r.text[:250]}", flush=True)
                continue
            ep = clean_json(r.json()["choices"][0]["message"]["content"])
            if isinstance(ep, dict):
                print(f"Script created by {model}", flush=True)
                return ep
        except Exception as e:
            print(f"GitHub AI error {model}: {e}", flush=True)
    return None


def gemini_ai(prompt):
    if not GEMINI_KEY:
        return None

    for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
        try:
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
            r = SESSION.post(
                url,
                params={"key": GEMINI_KEY},
                json={
                    "contents": [{"parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "temperature": 0.9,
                        "responseMimeType": "application/json",
                    },
                },
                timeout=90,
            )
            if r.status_code != 200:
                print(f"Gemini {model}: HTTP {r.status_code} {r.text[:250]}", flush=True)
                continue
            ep = clean_json(r.json()["candidates"][0]["content"]["parts"][0]["text"])
            if isinstance(ep, dict):
                print(f"Script created by Gemini {model}", flush=True)
                return ep
        except Exception as e:
            print(f"Gemini error {model}: {e}", flush=True)
    return None


def pick_story(stories):
    if not stories:
        return None

    candidates = stories[:30]
    prompt = f"""
You are the editorial chief of THE CHRONO ARCHIVE, an elite watchmaking documentary Reels account.

Choose ONE real, genuinely interesting, RECENT story from these candidates.
Prioritize:
- actual recent announcements, discoveries, controversies, records, innovations, launches
- stories with a surprising angle and a strong visual explanation
- stories viewers would genuinely care about
- avoid generic product listing articles, SEO fluff, duplicates, and boring press releases
- do not invent a story or facts beyond candidate information

Return JSON only:
{{"index":0,"reason":"short editorial reason","angle":"specific storytelling angle"}}

Candidates:
{json.dumps(candidates, ensure_ascii=False)}
"""
    ep = gemini_ai(prompt) or github_ai(prompt)
    if ep:
        try:
            idx = int(ep.get("index", 0))
            idx = max(0, min(idx, len(candidates) - 1))
            selected = candidates[idx]
            selected["editorial_reason"] = str(ep.get("reason", ""))
            selected["angle"] = str(ep.get("angle", ""))
            return selected
        except Exception:
            pass

    # Fallback: pick newest candidate, not a hardcoded topic
    return candidates[0]


def make_script(story, research):
    prompt = f"""
You write exceptional short horology documentaries for THE CHRONO ARCHIVE.
This episode must be based on THIS REAL RECENT STORY, not a generic watch topic.

STORY:
{json.dumps(story, ensure_ascii=False)}

RESEARCH:
{research[:9000]}

Create an approximately 45-65 second Reel, 6-8 beats.
The style is premium documentary / cinematic watch journalism. Natural, intelligent,
enthusiastic, conversational, with occasional genuinely funny lines. Never sound
like an advertisement or AI encyclopedia.

OPENING:
First beat must be a 1-2 second attention-grabbing line, paradox, surprise,
or bold factual statement. Never welcome viewers. Never waste time with setup.

STRUCTURE:
1. Hook immediately.
2. Reveal what actually happened in this recent story.
3. Explain why it matters to watch enthusiasts or industry.
4. Include verified mechanics/history/context when relevant.
5. End with a satisfying payoff or smart final thought.

VOICE:
- Mix journalist narration and conversational watch nerd explaining it to a friend.
- Some episodes can start with 2-4 seconds of music/no narration. If so, first
  scene narration may be empty, duration_hint 2-4, visual_mode photo/diagram.
- No forced jokes. A funny line when natural.
- Sentences should vary in length.
- Avoid generic CTA.
- Do not fabricate quotes, dates, prices, technical specifications, or claims.
- If research does not confirm a detail, don't state it as fact.

VISUAL BEATS:
Each scene needs metadata:
narration, visual_mode (diagram/photo/split/timeline/title/macro),
visual_query (specific 2-5 words describing what's shown),
screen_text (max 5 words),
callout (brief extra label or empty),
duration_hint (2-8 seconds).

Use visuals related to the actual story—not random gears for every scene.
Provide varied scene ideas:
real product/brand imagery cutaway,
technical animated diagram,
macro mechanical detail,
timeline,
comparison split,
editorial headline card.
No more than two consecutive same visual_mode.

Return JSON only:
{{
"title":"short editorial title",
"caption":"engaging 2-3 sentence caption and hashtags",
"scenes":[
{{"narration":"...","visual_mode":"photo","visual_query":"specific image query","screen_text":"SHORT WORDS","callout":"small label","duration_hint":4}}
]
}}
"""
    return gemini_ai(prompt) or github_ai(prompt)


# ============================================================
# SCRIPT FALLBACK — STORY SPECIFIC
# ============================================================

def fallback_script(story):
    title = story["title"]
    desc = story.get("description", "")
    return {
        "title": title[:55],
        "caption": f"{title}\n\nA recent horology story worth a closer look. #watches #horology #watchmaking #thechronoarchive",
        "scenes": [
            {"narration": f"Here's the watch story that caught our eye: {title}.", "visual_mode": "photo", "visual_query": title[:90], "screen_text": "THE LATEST STORY", "callout": "", "duration_hint": 5},
            {"narration": desc[:180] or "The details matter here, and the story goes deeper than the headline.", "visual_mode": "photo", "visual_query": title[:80], "screen_text": "WHAT HAPPENED", "callout": "", "duration_hint": 6},
            {"narration": "The bigger question is what this means for the people actually making and wearing watches.", "visual_mode": "diagram", "visual_query": "watch movement mechanism", "screen_text": "WHY IT MATTERS", "callout": "", "duration_hint": 6},
            {"narration": "Because in this industry, the smallest detail can carry a century of history.", "visual_mode": "macro", "visual_query": "watchmaking tools movement", "screen_text": "BEYOND THE HEADLINE", "callout": "", "duration_hint": 6},
            {"narration": "And that's why this one is worth keeping an eye on.", "visual_mode": "photo", "visual_query": title[:80], "screen_text": "WATCH THIS SPACE", "callout": "", "duration_hint": 5},
        ],
    }


def generate_episode(story, research):
    ep = make_script(story, research)
    if ep and len(ep.get("scenes", [])) >= 4:
        return ep
    print("AI script fallback engaged.", flush=True)
    return fallback_script(story)


def fallback_story():
    return {
        "title": "Horology story: mechanical watches",
        "url": "https://www.google.com/search?q=watchmaking+news",
        "published": datetime.now(timezone.utc).isoformat(),
        "description": "No recent story could be verified. This episode will be an evergreen explainer.",
        "source": "Fallback",
    }

# ============================================================
# IMAGE DISCOVERY
# ============================================================

def download_image(url):
    r = SESSION.get(url, timeout=50)
    r.raise_for_status()
    im = Image.open(BytesIO(r.content)).convert("RGB")
    if im.width < 360 or im.height < 260:
        raise ValueError("Image resolution too small")
    return im


def pixabay_image(query, used):
    if not PIXABAY_KEY:
        return None

    terms = [
        query,
        " ".join(query.split()[-2:]),
        "watch mechanism",
        "luxury watch macro",
        "watchmaker",
    ]
    for term in terms:
        term = (term or "").strip()
        if not term:
            continue
        try:
            r = SESSION.get(
                "https://pixabay.com/api/",
                params={
                    "key": PIXABAY_KEY,
                    "q": term,
                    "image_type": "photo",
                    "safesearch": "true",
                    "per_page": 18,
                },
                timeout=30,
            )
            if r.status_code != 200:
                continue
            hits = r.json().get("hits", [])
            random.shuffle(hits)
            for hit in hits:
                url = hit.get("largeImageURL") or hit.get("webformatURL")
                if not url or url in used:
                    continue
                try:
                    im = download_image(url)
                    used.add(url)
                    print(f"Pixabay photo selected: {term}", flush=True)
                    return im
                except Exception:
                    pass
        except Exception as e:
            print(f"Pixabay error: {e}", flush=True)
    return None


def wikimedia_image(query, used):
    try:
        r = SESSION.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": f"filetype:bitmap {query}",
                "gsrnamespace": 6,
                "gsrlimit": 12,
                "prop": "imageinfo",
                "iiprop": "url",
                "iiurlwidth": 1200,
                "format": "json",
            },
            timeout=35,
        )
        r.raise_for_for_status()
        pages = r.json().get("query", {}).get("pages", {})
        entries = list(pages.values())
        random.shuffle(entries)
        for p in entries:
            info = p.get("imageinfo", [{}])[0]
            url = info.get("thumburl") or info.get("url")
            if not url or url in used:
                continue
            try:
                im = download_image(url)
                used.add(url)
                return im
            except Exception:
                pass
    except Exception as e:
        print(f"Wikimedia search error: {e}", flush=True)
    return None


def get_photo(query, used):
    im = pixabay_image(query, used)
    if im is not None:
        return im
    im = wikimedia_image(query, used)
    if im is not None:
        return im
    return None


# ============================================================
# MOTION GRAPHICS ENGINE — PIL FRAME GENERATION
# ============================================================

GOLD = (221, 180, 106)
CREAM = (242, 237, 223)
INK = (8, 11, 17)
BLUE = (70, 159, 205)
RED = (203, 86, 73)

def font(size, bold=True):
    choices = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    ]
    for p in choices:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def crop_cover(im, size=(W, H)):
    im = im.convert("RGB")
    sw, sh = size
    scale = max(sw / im.width, sh / im.height)
    im = im.resize((int(im.width * scale), int(im.height * scale)), Image.Resampling.LANCZOS)
    x = (im.width - sw) // 2
    y = (im.height - sh) // 2
    return im.crop((x, y, x + sw, y + sh))


def darken(im, amount=0.48):
    overlay = Image.new("RGBA", im.size, (0, 0, 0, int(255 * amount)))
    return Image.alpha_composite(im.convert("RGBA"), overlay)


def draw_brand(draw, scene_num):
    draw.text((55, 55), "THE CHRONO ARCHIVE", font=font(32), fill=GOLD)
    draw.text((55, 108), f"FIELD NOTE  /  {scene_num:02d}", font=font(24, False), fill=CREAM)


def wrap_text(draw, text, fnt, max_width):
    words = str(text or "").split()
    lines, current = [], ""
    for word in words:
        test = (current + " " + word).strip()
        if draw.textbbox((0, 0), test, font=fnt)[2] <= max_width:
            current = test
        else:
            if current:
                lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def rounded(draw, box, radius, fill, outline=None, width=2):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline, width=width)


def base_graphic(scene, index, frame, duration):
    """Dark editorial background with animated radial sweep and grain."""
    t = frame / max(1, duration * FPS)
    im = Image.new("RGB", (W, H), INK)
    d = ImageDraw.Draw(im)
    # radial concentric rings
    cx, cy = W // 2, H // 2
    for rad in range(160, 1000, 110):
        d.ellipse((cx-rad, cy-rad, cx+rad, cy+rad), outline=(25, 31, 40), width=2)
    # Animated sweep line
    angle = math.radians((frame / max(1, duration * FPS)) * 360 + index * 43)
    x2 = cx + int(700 * math.cos(angle))
    y2 = cy + int(700 * math.sin(angle))
    d.line((cx, cy, x2, y2), fill=(80, 68, 48), width=3)
    # grain
    for _ in range(80):
        x, y = random.randrange(W), random.randrange(H)
        d.point((x, y), fill=(random.randrange(12, 30), random.randrange(12, 30), random.randrange(12, 30)))
    return im


def draw_gears(draw, center, frame, duration):
    cx, cy = center
    for k, radius in enumerate((270, 190, 125)):
        teeth = 14 + k * 4
        rotation = frame * (0.035 if k % 2 == 0 else -0.05)
        pts = []
        for n in range(teeth * 2):
            a = rotation + n * math.pi / teeth
            r = radius if n % 2 == 0 else radius * 0.86
            pts.append((cx + r * math.cos(a), cy + r * math.sin(a)))
        draw.polygon(pts, outline=(110, 87, 56))
        draw.ellipse((cx-radius*0.7, cy-radius*0.7, cx+radius*0.7, cy+radius*0.7), outline=GOLD, width=4)
        draw.ellipse((cx-radius*0.24, cy-radius*0.24, cx+radius*0.24, cy+radius*0.24), outline=CREAM, width=3)


def draw_timeline(draw, frame, duration):
    x0, x1 = 120, 960
    y = 1000
    draw.line((x0, y, x1, y), fill=GOLD, width=8)
    labels = ["ORIGIN", "BREAKTHROUGH", "TODAY"]
    for i, label in enumerate(labels):
        x = x0 + i * (x1 - x0) // 2
        draw.ellipse((x-20, y-20, x+20, y+20), fill=GOLD)
        draw.text((x-80, y+60), label, font=font(26), fill=CREAM)
    progress = min(1.0, frame / max(1, duration * FPS))
    px = x0 + int((x1-x0)*progress)
    draw.ellipse((px-24, y-24, px+24, y+24), fill=RED, outline=CREAM, width=3)


def draw_balance(draw, frame):
    cx, cy = W // 2, 900
    r = 260
    draw.ellipse((cx-r, cy-r, cx+r, cy+r), outline=GOLD, width=8)
    draw.ellipse((cx-r+35, cy-r+35, cx+r-35, cy+r-35), outline=(100, 110, 125), width=3)
    angle = math.sin(frame * 0.15) * 0.6
    draw.line((cx-180, cy, cx+180, cy), fill=CREAM, width=10)
    draw.line((cx, cy-180, cx, cy+180), fill=GOLD, width=8)
    draw.arc((cx-r+40, cy-r+40, cx+r-40, cy+r-40), start=20+frame*3, end=140+frame*3, fill=BLUE, width=10)
    draw.ellipse((cx-20, cy-20, cx+20, cy+20), fill=GOLD)


def diagram_frame(scene, index, frame, duration):
    im = base_graphic(scene, index, frame, duration)
    d = ImageDraw.Draw(im)
    mode = (scene.get("visual_mode") or "diagram").lower()

    if mode == "timeline":
        draw_timeline(d, frame, duration)
    elif mode in ("diagram", "macro", "split"):
        draw_gears(d, (W//2, H//2), frame, duration)
        draw_balance(d, frame)
        if mode == "split":
            d.rectangle((40, 500, W//2-10, 1400), outline=BLUE, width=5)
            d.rectangle((W//2+10, 500, W-40, 1400), outline=GOLD, width=5)

    draw_brand(d, index + 1)

    callout = (scene.get("callout") or "").strip()
    if callout:
        rounded(d, (70, 350, W-70, 470), 24, (12, 17, 25), outline=GOLD, width=3)
        d.text((95, 382), callout[:55], font=font(30), fill=CREAM)

    return im


# ============================================================
# EDITORIAL PHOTO CUTAWAYS + MOTION
# ============================================================

def photo_frame(photo, scene, index, frame, duration):
    im = crop_cover(photo)
    # Static crisp photo: no zoompan. Only editorial framing / timed inserts.
    mode = (scene.get("visual_mode") or "photo").lower()
    if mode == "split":
        im = im.resize((W, H))
        # lower band becomes graphic panel
        graphic = diagram_frame(scene, index, frame, duration)
        im.paste(graphic.crop((0, 1000, W, H)), (0, 1000))
    elif mode == "macro":
        # Crisp macro crop, not a slow zoom.
        im = crop_cover(photo, (W, 1300))
        canvas = Image.new("RGB", (W, H), INK)
        canvas.paste(im, (0, 300))
        im = canvas

    im = darken(im, 0.34)
    d = ImageDraw.Draw(im)
    draw_brand(d, index + 1)

    text = (scene.get("screen_text") or "").upper()
    if text:
        f = font(72)
        lines = wrap_text(d, text, f, W-130)[:3]
        y = 1370
        for line in lines:
            d.text((65, y), line, font=f, fill=CREAM, stroke_width=3, stroke_fill=INK)
            y += 95

    callout = (scene.get("callout") or "").strip()
    if callout:
        rounded(d, (70, 300, W-70, 420), 24, (10, 13, 18), outline=GOLD, width=2)
        d.text((95, 338), callout[:55], font=font(30), fill=GOLD)
    return im


# ============================================================
# CAPTIONS / AUDIO / RENDER
# ============================================================

async def tts(text, path):
    communicate = edge_tts.Communicate(text=text, voice=VOICE, rate="+2%", pitch="+0Hz")
    await communicate.save(path)


def probe_duration(path):
    raw = subprocess.check_output([
        "ffprobe", "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", path
    ])
    return float(raw.decode().strip())


def create_soundbed(duration, output):
    """Synthetic warm cinematic bed and mechanical ticks, entirely generated."""
    sr = 44100
    n = int(sr * duration)
    t = np.arange(n) / sr

    # Quiet warm harmonic drone
    bed = 0.05 * np.sin(2 * np.pi * 55 * t)
    bed += 0.025 * np.sin(2 * np.pi * 82.4 * t)
    bed += 0.018 * np.sin(2 * np.pi * 110 * t)

    # Slow pulse
    pulse = 0.5 + 0.5 * np.sin(2 * np.pi * 0.18 * t)
    bed *= (0.72 + 0.28 * pulse)

    # Soft generated ticks, slightly irregular
    tick = np.zeros(n, dtype=np.float32)
    rng = np.random.default_rng(2026)
    positions = []
    pos = 0.25
    while pos < duration:
        positions.append(pos)
        pos += rng.uniform(0.38, 0.68)

    for pos in positions:
        start = int(pos * sr)
        length = min(int(0.035 * sr), n - start)
        if length <= 0:
            continue
        env = np.exp(-np.linspace(0, 8, length))
        wave = rng.normal(0, 1, length) * env * 0.09
        tick[start:start+length] += wave

    mix = bed + tick
    mix = np.clip(mix, -0.65, 0.65)
    pcm = (mix * 32767).astype(np.int16)

    import wave
    with wave.open(output, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def add_caption(im, word, progress=0):
    d = ImageDraw.Draw(im)
    word = (word or "").upper()
    if not word:
        return im
    f = font(52)
    box = d.textbbox((0, 0), word, font=f)
    tw = box[2] - box[0]
    x = (W - tw) // 2
    y = 1580
    rounded(d, (x-28, y-15, x+tw+28, y+80), 20, (0, 0, 0, 190))
    d.text((x, y), word, font=f, fill=GOLD)
    return im


def make_scene_video(scene, index, photo, audio, output):
    voice_duration = probe_duration(audio)
    duration = max(2.5, voice_duration + 0.18)
    frames = int(duration * FPS)
    mode = (scene.get("visual_mode") or "photo").lower()

    # One frame per second graphic/photo variation. No artificial zoom.
    frame_dir = f"{WORK}/frames_{index}"
    os.makedirs(frame_dir, exist_ok=True)

    for f in range(frames):
        second = f // FPS
        switch = (second % 3 == 2 and photo is not None and mode not in ("photo", "fullbleed"))
        if photo is not None and (mode in ("photo", "fullbleed", "macro", "split") or switch):
            base = photo_frame(photo, scene, index, f, duration)
        else:
            base = diagram_frame(scene, index, f, duration)

        # Captions are phrase captions, timed to the scene. Actual words from narration.
        narration_words = (scene.get("narration") or "").split()
        if narration_words:
            count = max(1, int((f / FPS) / duration * len(narration_words)))
            phrase = " ".join(narration_words[max(0, count-3):count])
            base = add_caption(base, phrase)

        base.convert("RGB").save(f"{frame_dir}/frame_{f:05d}.jpg", quality=90)

    # Encode frames + scene audio
    subprocess.run([
        "ffmpeg", "-y",
        "-framerate", str(FPS),
        "-i", f"{frame_dir}/frame_%05d.jpg",
        "-i", audio,
        "-vf", "format=yuv420p",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-c:a", "aac",
        "-b:a", "160k",
        "-shortest",
        output,
    ], check=True)


def render_episode(scenes):
    used = set()
    clips = []
    for i, scene in enumerate(scenes):
        narration = (scene.get("narration") or "").strip()
        if not narration:
            continue

        print(f"Rendering scene {i+1}/{len(scenes)}", flush=True)
        query = scene.get("visual_query") or "watch movement"
        photo = get_photo(query, used)
        audio = f"{WORK}/voice_{i}.mp3"
        clip = f"{WORK}/clip_{i}.mp4"

        asyncio.run(tts(narration, audio))
        make_scene_video(scene, i, photo, audio, clip)
        clips.append(clip)

    if len(clips) < 4:
        raise RuntimeError("Episode needs at least four rendered scenes")

    concat_file = f"{WORK}/concat.txt"
    with open(concat_file, "w", encoding="utf-8") as f:
        for clip in clips:
            f.write(f"file '{os.path.abspath(clip)}'\n")

    out = f"{WORK}/final_reel.mp4"
    subprocess.run([
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0",
        "-i", concat_file,
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-movflags", "+faststart",
        out,
    ], check=True)

    print(f"Rendered: {out}", flush=True)
    return out


# ============================================================
# INSTAGRAM RESUMABLE REELS PUBLISH
# ============================================================

def publish(video_path, caption):
    if not IG_ID or not IG_TOKEN:
        raise RuntimeError("Instagram credentials missing")

    base = f"https://graph.facebook.com/{GRAPH_VERSION}"
    size = os.path.getsize(video_path)

    create = SESSION.post(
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
    print("Create upload container:", create.text, flush=True)
    create.raise_for_status()
    data = create.json()
    cid = data.get("id")
    uri = data.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{cid}"

    if not cid:
        raise RuntimeError("No Instagram container ID returned")

    with open(video_path, "rb") as f:
        uploaded = SESSION.post(
            uri,
            headers={
                "Authorization": f"OAuth {IG_TOKEN}",
                "offset": "0",
                "file_size": str(size),
                "Content-Type": "application/octet-stream",
            },
            data=f,
            timeout=300,
        )
    print("Upload response:", uploaded.status_code, uploaded.text, flush=True)
    uploaded.raise_for_status()

    for attempt in range(40):
        status = SESSION.get(
            f"{base}/{cid}",
            params={"fields": "status_code,status", "access_token": IG_TOKEN},
            timeout=60,
        )
        status.raise_for_status()
        info = status.json()
        print("Processing:", info, flush=True)

        if info.get("status_code") == "FINISHED":
            break
        if info.get("status_code") in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {info}")
        time.sleep(10)
    else:
        raise TimeoutError("Instagram video processing timed out")

    pub = SESSION.post(
        f"{base}/{IG_ID}/media_publish",
        data={"creation_id": cid, "access_token": IG_TOKEN},
        timeout=120,
    )
    print("Publish response:", pub.text, flush=True)
    pub.raise_for_status()
    return pub.json()


# ============================================================
# MAIN — FIND A RECENT STORY, RESEARCH IT, MAKE A REEL
# ============================================================

def main():
    print("=" * 70, flush=True)
    print("THE CHRONO ARCHIVE — CURRENT STORY EDITION", flush=True)
    print("Gemini:", bool(GEMINI_KEY), "| GitHub Models:", bool(GH_TOKEN), "| Pixabay:", bool(PIXABAY_KEY), flush=True)
    print("=" * 70, flush=True)

    if not DRY_RUN and (not IG_ID or not IG_TOKEN):
        raise RuntimeError("IG_USER_ID or IG_TOKEN secret is missing")

    # 1) Discover CURRENT stories online
    stories = get_recent_watch_stories()
    if not stories:
        print("No RSS stories found. Searching current web results...", flush=True)
        story = fallback_story()
    else:
        # AI editorial selection based on recency + interest
        story = pick_story(stories)
    print("Selected current story:", story.get("title"), flush=True)
    print("Source:", story.get("url"), flush=True)

    # 2) Research story
    research = research_story(story)
    print("Research chars:", len(research), flush=True)

    # 3) Script based on researched facts
    episode = generate_episode(story, research)
    scenes = episode.get("scenes", [])[:8]
    if len(scenes) < 4:
        episode = fallback_script(story)
        scenes = episode["scenes"]

    # 4) Render video
    print("Episode:", episode.get("title"), "| scenes:", len(scenes), flush=True)
    video = render_episode(scenes)

    # 5) Publish
    if DRY_RUN:
        print("DRY_RUN: video generated, Instagram publishing skipped.", flush=True)
        return

    result = publish(video, episode.get("caption", episode.get("title", "")))
    print("=" * 70, flush=True)
    print("PUBLISHED:", result.get("id"), flush=True)
    print("=" * 70)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print("FATAL:", str(exc), flush=True)
        raise
