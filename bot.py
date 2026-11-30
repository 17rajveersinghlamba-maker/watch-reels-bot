import asyncio
import html
import io
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import time
import urllib.parse
import wave
import xml.etree.ElementTree as ET

import edge_tts
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v24.0").strip()
VOICE_NAME = os.environ.get("VOICE_NAME", "en-GB-RyanNeural").strip()
EPISODE_MODE = os.environ.get("EPISODE_MODE", "auto").strip().lower()
CUSTOM_TOPIC = os.environ.get("CUSTOM_TOPIC", "").strip()
VOICE_FILE = os.environ.get("VOICE_FILE", "").strip()

BRAND_NAME = "THE CHRONO ARCHIVE"
HANDLE = "@rajveersinghlamba1"
WIDTH, HEIGHT = 1080, 1920
FPS = 30
STATE_FILE = "episode_state.json"

RSS_FEEDS = [
    "https://www.hodinkee.com/articles/rss.xml",
    "https://wornandwound.com/feed/",
    "https://www.fratellowatches.com/feed/",
    "https://www.watchtime.com/feed/",
]

SKIP_TITLE_WORDS = (
    "what's selling where",
    "bring a loupe",
    "talking watches",
    "podcast",
    "weekly roundup",
    "deals",
    "gift guide",
)

NORMIE_EXPLAINERS = [
    {
        "tag": "NORMIE DECODER",
        "hook": "A mechanical watch has no battery—yet a tiny wheel inside swings eighteen thousand times an hour.",
        "series": "Episode {ep} of explaining watch stuff to normies without the snobby jargon.",
        "explain": "That balance wheel acts like a high-speed pendulum. Each swing lets gears step forward using nothing but energy stored in a wound mainspring.",
        "payoff": "No charger, no software—just tension, metal, and timing.",
    },
    {
        "tag": "NORMIE DECODER",
        "hook": "Touch a real dive watch bezel and it refuses to turn clockwise—and that rule protects divers.",
        "series": "Episode {ep} of breaking down what's happening in the watch world for normal people.",
        "explain": "Divers align the bezel with the minute hand to track elapsed time. One-way clicks mean a bump can only show less time left—never fake extra air.",
        "payoff": "Good engineering keeps a mistake from lying to you underwater.",
    },
    {
        "tag": "NORMIE DECODER",
        "hook": "The red stones inside a luxury watch aren't decoration—they're microscopic friction armor.",
        "series": "Episode {ep} of teaching you what's actually going on inside watchmaking.",
        "explain": "Gear pivots spin constantly inside a movement. Synthetic rubies are super hard and smooth, holding tiny drops of oil so metal doesn't grind itself down.",
        "payoff": "Tiny rubies are a big reason mechanical watches outlive trends.",
    },
    {
        "tag": "NORMIE DECODER",
        "hook": "Almost every watch ad parks the hands at ten past ten—and it's a deliberate visual trick.",
        "series": "Episode {ep} of decoding watch culture for everyday people.",
        "explain": "At other hours, the hands cover the logo, sub-dials, or date window. Ten-ten frames the dial cleanly and opens up the symmetry.",
        "payoff": "Once you spot it, you see that framing trick on every watch ad.",
    },
]


def require_secrets():
    missing = [k for k, v in (("IG_USER_ID", IG_USER_ID), ("IG_TOKEN", IG_TOKEN)) if not v]
    if missing:
        raise RuntimeError("Missing GitHub Actions secrets: " + ", ".join(missing))


def load_episode_number():
    ep = 1
    if os.path.isfile(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                ep = int(data.get("episode", 0)) + 1
        except Exception:
            ep = 1
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"episode": ep}, f)
    except Exception:
        pass
    return ep


def clean_text(raw):
    txt = html.unescape(raw or "")
    txt = re.sub(r"<[^>]+>", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


def extract_image_url(item, raw_xml=""):
    for elem in item.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag in ("content", "thumbnail", "enclosure"):
            url = (elem.attrib.get("url") or "").strip()
            if url.startswith("http") and any(ext in url.lower() for ext in (".jpg", ".jpeg", ".png", ".webp")):
                return url
    m = re.search(r'<img[^>]+src=["\'](https?://[^"\']+)["\']', raw_xml, re.IGNORECASE)
    return m.group(1).strip() if m else ""


def is_likely_text_graphic(im, url=""):
    """Filters out wide/square editorial promo banners and text-heavy graphics."""
    lower_url = url.lower()
    if any(k in lower_url for k in ("business", "promo", "banner", "newsletter", "header", "graphic", "collage")):
        return True
    w, h = im.size
    if w < 500 or h < 350:
        return True
    ratio = w / max(h, 1)
    # Reject ultra-wide horizontal banners that crop badly in vertical Reels
    if ratio > 1.85:
        return True
    # Sample edge contrast to skip graphic cards with big flat color blocks + text
    thumb = im.resize((120, 120))
    pixels = list(thumb.getdata())
    avg_luma = sum(0.299 * r + 0.587 * g + 0.114 * b for r, g, b in pixels) / len(pixels)
    high_contrast = sum(
        1 for r, g, b in pixels if abs((0.299 * r + 0.587 * g + 0.114 * b) - avg_luma) > 85
    ) / len(pixels)
    return high_contrast > 0.42


def fetch_scene_stories_and_photos():
    stories = []
    photos = []
    feeds = list(RSS_FEEDS)
    random.shuffle(feeds)

    for feed_url in feeds:
        try:
            resp = requests.get(
                feed_url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; ChronoArchiveBot/8.0)"},
                timeout=10,
            )
            if resp.status_code != 200 or not resp.text:
                continue
            root = ET.fromstring(resp.text)
            for item in root.findall(".//item")[:8]:
                title = clean_text(item.findtext("title"))
                desc = clean_text(item.findtext("description"))
                item_xml = ET.tostring(item, encoding="unicode", method="xml")
                img_url = extract_image_url(item, item_xml)
                t_low = title.lower()
                if len(title) >= 14 and not any(bad in t_low for bad in SKIP_TITLE_WORDS):
                    stories.append((title, desc))
                    if img_url and len(photos) < 3:
                        try:
                            ir = requests.get(
                                img_url,
                                headers={"User-Agent": "Mozilla/5.0 (compatible; ChronoArchiveBot/8.0)"},
                                timeout=10,
                            )
                            if ir.status_code == 200 and len(ir.content) > 20000:
                                im = Image.open(io.BytesIO(ir.content)).convert("RGB")
                                if not is_likely_text_graphic(im, img_url):
                                    photos.append(im)
                        except Exception:
                            pass
        except Exception:
            continue

    random.shuffle(stories)
    return stories, photos


def build_episode(ep_num):
    scene_stories, photos = fetch_scene_stories_and_photos()

    if CUSTOM_TOPIC:
        topic = re.sub(r"\s+", " ", CUSTOM_TOPIC).strip()[:75]
        hook = f"Hot take in the watch world: {topic} is changing the conversation around what matters on wrist."
        series = f"Episode {ep_num} of breaking down what's happening in the watch scene."
        explain = (
            f"Looking closely at {topic}, collectors care most about case proportions, dial clarity, "
            f"and whether the mechanics feel purposeful."
        )
        payoff = "Hype moves fast—clean design and solid mechanics hold up."
        badge = f"EP. {ep_num}  •  WATCH SCENE"
        mode_used = "CUSTOM"
    else:
        use_scene = (EPISODE_MODE == "scene") or (EPISODE_MODE == "auto" and ep_num % 2 == 1)
        if use_scene and scene_stories:
            title, desc = scene_stories[0]
            clean_title = title[:68].rstrip(" .")
            clean_desc = desc[:125].rsplit(" ", 1)[0].rstrip(" .") if len(desc) > 45 else ""
            hook = f"The watch scene won't stop talking about {clean_title}—and there's a real reason why."
            series = f"Episode {ep_num} of teaching you what's happening in the watch scene right now."
            explain = (
                f"{clean_desc}."
                if clean_desc
                else "Collectors are looking past the launch noise to check sizing, dial execution, and what's happening inside the case."
            )
            payoff = "A release only earns respect when the details hold up up close."
            badge = f"EP. {ep_num}  •  WATCH SCENE"
            mode_used = "SCENE"
        else:
            item = random.choice(NORMIE_EXPLAINERS)
            hook = item["hook"]
            series = item["series"].format(ep=ep_num)
            explain = item["explain"]
            payoff = item["payoff"]
            badge = f"EP. {ep_num}  •  {item['tag']}"
            mode_used = "NORMIE"

    lines = [hook, series, explain, payoff]
    print(f"[1/5] Episode {ep_num} ({mode_used}): {badge} (photos={len(photos)})", flush=True)
    return {"ep_num": ep_num, "badge": badge, "lines": lines, "photos": photos}


async def _tts_stream(text, mp3_path, voice):
    comm = edge_tts.Communicate(text, voice, rate="+5%", pitch="+0Hz", volume="+6%")
    timings = []
    with open(mp3_path, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 10_000_000.0
                d = chunk["duration"] / 10_000_000.0
                timings.append({"word": chunk["text"], "start": s, "end": s + max(d, 0.10)})
    return timings


def get_duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path]
    ).decode("utf-8").strip()
    return float(out)


def build_voice(episode, mp3_path="voice.mp3"):
    spoken = "  ".join(episode["lines"])
    words = spoken.split()

    if VOICE_FILE and os.path.isfile(VOICE_FILE):
        print(f"[2/5] Using repo voice file ({VOICE_FILE})...", flush=True)
        subprocess.run(
            ["ffmpeg",
