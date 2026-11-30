#!/usr/bin/env python3
"""THE CHRONO ARCHIVE — Research-first watch Reel generator.

PIPELINE:
1. Discover a Hodinkee article.
2. Scrape the COMPLETE article text and images.
3. Gemini reads the entire article and extracts exact watch identities,
   factual details, visual characteristics, and a five-scene story.
4. Gemini matches the article's own images to the five scenes FIRST.
5. Reuse article images whenever they genuinely match a scene.
6. Only uncovered scenes use external image searches.
7. Gemini vision judges external image candidates.
8. Stop external candidate judging immediately at score >= 90.
9. Edge TTS + music + captions + motion + crossfades.
10. Save Reel + JSON, upload to GitHub Release, optionally publish to Instagram.

Required:
    GEMINI_KEY

Optional:
    GH_TOKEN
    REPO
    IG_USER_ID
    IG_TOKEN
    PUBLIC_REEL_BASE_URL
    TOPIC_QUERY
    REEL_COUNT
    CONTENT_MODE=reel
    PUBLISH=true
    TTS_VOICE=en-US-AndrewNeural
    TTS_RATE=+3%
    TTS_PITCH=-2Hz
    MUSIC_GAIN=0.20
"""

import base64
import hashlib
import html
import io
import json
import logging
import os
import random
import re
import subprocess
import time
import xml.etree.ElementTree as ET

from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse, quote_plus

import requests
from PIL import (
    Image,
    ImageDraw,
    ImageEnhance,
    ImageFilter,
    ImageFont,
    ImageOps,
)

# ============================================================
# CONFIG
# ============================================================

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
REELS = ROOT / "reels"
MUSIC_DIR = ROOT / "music"
USED_FILE = REELS / "used_articles.json"

GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()

MODELS = [
    "gemini-2.5-flash",
    "gemini-flash-latest",
    "gemini-flash-lite-latest",
]

CONTENT_MODE = os.getenv("CONTENT_MODE", "reel").strip().lower()
PUBLISH = os.getenv("PUBLISH", "true").strip().lower() != "false"
REEL_COUNT = max(1, min(10, int(os.getenv("REEL_COUNT", "1"))))
TOPIC_QUERY = os.getenv("TOPIC_QUERY", "").strip()

TTS_VOICE = os.getenv("TTS_VOICE", "en-US-AndrewNeural")
TTS_RATE = os.getenv("TTS_RATE", "+3%")
TTS_PITCH = os.getenv("TTS_PITCH", "-2Hz")
MUSIC_GAIN = float(os.getenv("MUSIC_GAIN", "0.20"))

EDGE_VOICES = [
    TTS_VOICE,
    "en-US-AndrewNeural",
    "en-US-BrianNeural",
    "en-US-ChristopherNeural",
    "en-US-GuyNeural",
]

IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip().strip('"').strip("'")
GRAPH_API_BASE = os.getenv(
    "GRAPH_API_BASE", "https://graph.facebook.com/v27.0"
).rstrip("/")

PUBLIC_REEL_BASE_URL = os.getenv("PUBLIC_REEL_BASE_URL", "").strip().rstrip("/")
GH_TOKEN = os.getenv("GH_TOKEN", "").strip()
REPO = os.getenv("REPO", "").strip()

WIDTH, HEIGHT, FPS = 1080, 1920, 30
XFADE_SEC = 0.25
LOUDNORM = "loudnorm=I=-14:TP=-1.5:LRA=11"

MAX_ARTICLE_TEXT = 18000
MAX_IMAGES_PER_SCENE = 35
VISION_MIN_SCORE = 72
ARTICLE_IMAGE_LIMIT = 18
ARTICLE_IMAGE_MIN_SCORE = 70
EXTERNAL_EARLY_STOP_SCORE = 90

BAD_IMAGE_TERMS = (
    "logo", "avatar", "icon", "sprite", "author", "badge", "collage",
    "comparison", "banner", "header", "sponsor", "promo", "newsletter",
    "shop-banner", "related", "sidebar", "placeholder",
)

SKIP_STORY_TERMS = (
    "podcast", "business-of-watches", "business of watches",
    "talking watches", "newsletter", "gift-guide", "gift guide",
    "giveaway", "sweepstakes", "hodinkee-radio",
)

NON_RASTER_EXTS = (
    ".pdf", ".djvu", ".tif", ".tiff", ".svg", ".webm", ".ogg",
    ".ogv", ".mp3", ".mp4", ".wav", ".flac", ".avi", ".mov",
)

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/129.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.hodinkee.com/",
})

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("chrono")


# ============================================================
# GENERAL UTILITIES
# ============================================================

def run(cmd, timeout=240, check=True):
    result = subprocess.run(
        [str(x) for x in cmd],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )
    if check and result.returncode:
        raise RuntimeError(
            f"Command failed ({result.returncode}): {' '..join(map(str, cmd))}\n"
            f"{result.stderr[-2500:]}"
        )
    return result


def clean_text(value):
    value = html.unescape(str(value or ""))
    value = re.sub(r"<[^>]*>", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def is_photo_url(url):
    if not url:
        return False
    path = urlparse(url).path.lower()
    if any(path.endswith(ext) for ext in NON_RASTER_EXTS):
        return False
    return True


def prep_spoken_text(text):
    text = clean_text(text)
    text = text.replace(" — ", ", ")
    text = re.sub(r"\s+([,.!?])", r"\1", text)
    return text.strip()


def limit_scene(text, max_words=25):
    words = prep_spoken_text(text).split()
    if len(words) <= max_words:
        return " ".join(words)
    cut = " ".join(words[:max_words])
    m = re.match(r"^(.*[.!?])\s", cut + " ")
    if m and len(m.group(1).split()) >= 8:
        return m.group(1)
    return cut.rstrip(",;:-") + "."


def load_font(size, bold=False):
    candidates = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
            "/System/Library/Fonts/Helvetica.ttc",
        ]
    )
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def gemini_json(prompt, temperature=0.35, timeout=45, images=None):
    """Gemini JSON helper. Optional images are PIL images."""
    if not GEMINI_KEY:
        return None

    parts = [{"text": prompt}]

    if images:
        for image in images:
            buf = io.BytesIO()
            image.convert("RGB").save(buf, format="JPEG", quality=85)
            parts.append({
                "inline_data": {
                    "mime_type": "image/jpeg",
                    "data": base64.b64encode(buf.getvalue()).decode("ascii"),
                }
            })

    for model in MODELS:
        for attempt in range(2):
            try:
                r = SESSION.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": GEMINI_KEY},
                    json={
                        "contents": [{"role": "user", "parts": parts}],
                        "generationConfig": {
                            "responseMimeType": "application/json",
                            "temperature": temperature,
                        },
                    },
                    timeout=timeout,
                )

                if r.status_code == 404:
                    break
                if r.status_code in (429, 500, 502, 503, 504):
                    time.sleep(2 + attempt)
                    continue

                r.raise_for_status()
                result_parts = (
                    r.json().get("candidates", [{}])[0]
                    .get("content", {}).get("parts", [])
                )
                raw = "".join(p.get("text", "") for p in result_parts).strip()
                raw = re.sub(
                    r"^```(?:json)?\s*|\s*```$",
                    "",
                    raw,
                    flags=re.I,
                )
                start, end = raw.find("{"), raw.rfind("}")
                if start < 0 or end < 0:
                    raise ValueError("Gemini did not return JSON.")
                return json.loads(raw[start:end + 1])

            except Exception as exc:
                log.warning("Gemini JSON attempt failed (%s): %s", model, exc)
                time.sleep(1)

    return None


# ============================================================
# ARTICLE SCRAPER
# ============================================================

class ArticleParser(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "aside"}
    RELATED = {
        "related", "recommended", "trending", "sidebar", "more-from",
        "promo", "newsletter", "most-popular",
    }

    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.skip_depth = 0
        self.related_depth = 0
        self.paragraphs = []
        self.images = []
        self.seen_images = set()
        self.links = []
        self.title = ""
        self.in_p = False
        self.in_h1 = False
        self.paragraph = []
        self.heading = []

    def related_attrs(self, attrs):
        blob = " ".join([
            str(attrs.get("class") or ""),
            str(attrs.get("id") or ""),
            str(attrs.get("data-testid") or ""),
            str(attrs.get("aria-label") or ""),
        ]).lower()
        return any(t in blob for t in self.RELATED)

    def add_image(self, raw_url, context="", hero=False):
        if not raw_url or self.related_depth:
            return
        raw_url = raw_url.strip()
        if raw_url.startswith(("data:", "blob:")):
            return
        url = urljoin(self.base_url, raw_url)
        if urlparse(url).scheme not in ("http", "https") or not is_photo_url(url):
            return
        if any(term in url.lower() for term in BAD_IMAGE_TERMS):
            return
        if url not in self.seen_images:
            self.seen_images.add(url)
            self.images.append({
                "url": url,
                "meta": clean_text(context + " " + url).lower(),
                "is_hero": hero,
            })

    def handle_starttag(self, tag, raw_attrs):
        tag = tag.lower()
        attrs = dict(raw_attrs)

        if tag in self.SKIP:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return

        if self.related_attrs(attrs):
            self.related_depth += 1
            return

        if tag == "h1":
            self.in_h1 = True
            self.heading = []

        elif tag == "p":
            self.in_p = True
            self.paragraph = []

        elif tag == "meta":
            prop = (attrs.get("property") or attrs.get("name") or "").lower()
            if prop in ("og:image", "twitter:image", "twitter:image:src"):
                self.add_image(
                    attrs.get("content"),
                    attrs.get("alt", ""),
                    hero=True,
                )
            if prop in ("og:title", "twitter:title") and not self.title:
                self.title = clean_text(attrs.get("content"))

        elif tag == "img" and not self.related_depth:
            recent = self.paragraphs[-1][-250:] if self.paragraphs else ""
            context = " ".join([
                attrs.get("alt", ""),
                attrs.get("title", ""),
                attrs.get("class", ""),
                recent,
            ])

            chosen = ""
            for key in ("src", "data-src", "data-lazy-src", "data-original"):
                if attrs.get(key):
                    chosen = attrs[key]
                    break

            srcset = attrs.get("srcset") or attrs.get("data-srcset")
            if srcset:
                choices = []
                for item in srcset.split(","):
                    bits = item.strip().split()
                    if bits:
                        choices.append(bits[0])
                if choices:
                    chosen = choices[-1]

            if chosen:
                self.add_image(chosen, context, hero=("hero" in context.lower()))

        elif tag == "a":
            href = attrs.get("href", "").strip()
            if href:
                full = urljoin(self.base_url, href)
                if (
                    "hodinkee.com" in urlparse(full).netloc.lower()
                    and re.search(r"/20\d{2}/\d{1,2}/\d{1,2}/", full)
                    and full not in self.links
                ):
                    self.links.append(full)

    def handle_endtag(self, tag):
        tag = tag.lower()

        if tag in self.SKIP and self.skip_depth:
            self.skip_depth -= 1
            return
        if self.skip_depth:
            return

        if self.related_depth and tag in {"div", "section", "ul", "ol", "article"}:
            self.related_depth -= 1

        if tag == "h1" and self.in_h1:
            self.in_h1 = False
            self.title = clean_text("".join(self.heading)) or self.title

        elif tag == "p" and self.in_p:
            self.in_p = False
            p = clean_text("".join(self.paragraph))
            if len(p) >= 35:
                self.paragraphs.append(p)

    def handle_data(self, data):
        if self.skip_depth or self.related_depth:
            return
        if self.in_h1:
            self.heading.append(data)
        if self.in_p:
            self.paragraph.append(data)


def load_used():
    try:
        data = json.loads(USED_FILE.read_text(encoding="utf-8"))
        return set(data) if isinstance(data, list) else set()
    except Exception:
        return set()


def save_used(url):
    if not url:
        return
    REELS.mkdir(parents=True, exist_ok=True)
    used = load_used()
    used.add(url)
    USED_FILE.write_text(json.dumps(sorted(used)[-300:], indent=2), encoding="utf-8")


def fetch_candidates():
    candidates, seen = [], set()
    feeds = [
        "https://www.hodinkee.com/articles/rss.xml",
        "https://www.hodinkee.com/feed",
    ]

    for feed in feeds:
        try:
            response = SESSION.get(feed, timeout=20)
            if not response.ok or "<item" not in response.text:
                continue
            root = ET.fromstring(response.content)

            for item in root.findall(".//item"):
                title = clean_text(item.findtext("title"))
                link = (item.findtext("link") or "").strip()
                desc = clean_text(item.findtext("description"))

                if link and link not in seen:
                    seen.add(link)
                    candidates.append({
                        "title": title or "Watch story",
                        "url": link,
                        "summary": desc[:2000],
                    })

            if candidates:
                break

        except Exception as exc:
            log.warning("RSS error: %s", exc)

    try:
        response = SESSION.get("https://www.hodinkee.com/latest", timeout=25)
        response.raise_for_status()
        parser = ArticleParser(response.url)
        parser.feed(response.text)

        for link in parser.links[:50]:
            if link not in seen:
                seen.add(link)
                candidates.append({
                    "title": "Hodinkee watch article",
                "url": link,
                "summary": "",
            })

    except Exception as exc:
        log.warning("Latest discovery error: %s", exc)

    candidates = [
        c for c in candidates
        if not any(
            term in f"{c.get('title', '')} {c.get('url', '')}".lower()
            for term in SKIP_STORY_TERMS
        )
    ]

    return candidates[:70]


def scrape_article(candidate):
    url = candidate["url"]
    try:
        response = SESSION.get(url, timeout=30)
        response.raise_for_status()

        parser = ArticleParser(response.url)
        parser.feed(response.text)

        body = "\n\n".join(parser.paragraphs)
        body = body[:MAX_ARTICLE_TEXT]

        return {
            "title": parser.title or candidate.get("title") or "Watch story",
            "url": response.url,
            "text": body or candidate.get("summary") or "",
            "images": parser.images[:60],
        }

    except Exception as exc:
        log.warning("Article scrape failed (%s): %s", url, exc)
        return {
            "title": candidate.get("title") or "Watch story",
            "url": url,
            "text": candidate.get("summary") or "",
            "images": [],
        }


# ============================================================
# ARTICLE-FIRST AI RESEARCH
# ============================================================

def analyze_entire_article(article):
    """Gemini reads the article before any scene images are searched."""

    if not GEMINI_KEY:
        return {
            "article_summary": article["text"][:1200],
            "watch_identity": article["title"],
            "brand": "",
            "model": "",
            "reference": "",
            "dial": "",
            "watch_visual_description": article["title"],
            "people": [],
            "locations": [],
            "visual_facts": [],
        }

    prompt = f"""
You are the research editor and visual researcher for THE CHRONO ARCHIVE.

READ THE ENTIRE ARTICLE BELOW FIRST. Do not create generic watch imagery ideas.
Analyze all the article's facts and context before deciding what visual material
would accurately represent its story.

Extract:
1. A concise but accurate summary.
2. The exact watch brand.
3. The exact model.
4. Reference number, if explicitly stated.
5. Dial color, bezel, case, bracelet/strap, complications and distinctive details
   ONLY when the article provides them or they are visually identifiable.
6. A reliable search identity phrase for this exact watch.
7. People mentioned, and what the article says they do.
8. Locations mentioned.
9. Concrete visual facts from the article.
10. Important objects or scenes that could actually illustrate this story.

If the article covers multiple watches, list them all and identify the primary watch.
Do NOT invent reference numbers, specs, colors, history or people.
If something is not known, return an empty string.

Return JSON only:
{{
 "article_summary":"",
 "primary_subject":"",
 "brand":"",
 "model":"",
 "reference":"",
 "dial":"",
 "watch_visual_description":"",
 "other_watches":[
   {{"brand":"","model":"","reference":"","description":""}}
 ],
 "people":[
   {{"name":"","role":"","visual_search_phrase":""}}
 ],
 "locations":[],
 "visual_facts":[],
 "search_terms":[]
}}

ARTICLE TITLE:
{article['title']}

ARTICLE URL:
{article['url']}

FULL ARTICLE TEXT:
{article['text']}
"""

    research = gemini_json(prompt, temperature=0.15, timeout=60)
    if not research:
        log.warning("Article analysis failed; using conservative defaults.")
        return {
            "article_summary": article["text"][:1500],
            "primary_subject": article["title"],
            "brand": "",
            "model": "",
            "reference": "",
            "dial": "",
            "watch_visual_description": article["title"],
            "other_watches": [],
            "people": [],
            "locations": [],
            "visual_facts": [],
            "search_terms": [],
        }

    research.setdefault("brand", "")
    research.setdefault("model", "")
    research.setdefault("reference", "")
    research.setdefault("dial", "")
    research.setdefault("other_watches", [])
    research.setdefault("people", [])
    research.setdefault("locations", [])
    research.setdefault("visual_facts", [])
    research.setdefault("search_terms", [])

    log.info(
        "Article research: brand=%s model=%s ref=%s",
        research.get("brand"),
        research.get("model"),
        research.get("reference"),
    )

    return research


def generate_script(article, research, topic_query=""):
    if not GEMINI_KEY:
        return fallback_script(article)

    focus = (
        f"Additional user topic: {topic_query}\n"
        if topic_query else ""
    )

    prompt = f"""
You are writing a short, factual, conversational horology Instagram Reel.

The article has ALREADY BEEN READ AND ANALYZED.
Use the full article content and the research below to write a specific story.

{focus}

RULES:
- Exactly 5 scenes.
- 80-105 spoken words total.
- Scene 1 is a hook, maximum 14 words.
- Scenes 2-4 progress the story with concrete article details.
- Scene 5 ends on an interesting fact, insight, or opinion grounded in the story.
- Each scene should be 14-24 words, except scene 1 may be shorter.
- Conversational, natural, energetic without sounding like an advertisement.
- No invented facts or watch specifications.
- Avoid: "timeless", "game changer", "testament to", "in the world of watches",
  "iconic", "elevate", "journey".
- photo_hint must describe a literal image that would illustrate that scene.
- image_search must be a specific search query that can locate that image.
- image_search should include exact brand/model/reference if relevant.
- Do not make every scene simply a watch face close-up.
- Match the visual to the narration: use people, factory, historical image,
  wrist shot, caseback, movement, packaging, vintage advertising, etc. where relevant.
- view must be front, back, detail, wrist, people, workshop, historical, or environment.

ARTICLE RESEARCH:
{json.dumps(research, ensure_ascii=False)}

ARTICLE TITLE:
{article['title']}

ARTICLE TEXT:
{article['text']}

Return ONLY JSON:
{{
 "title":"",
 "caption":"",
 "scenes":[
  {{
   "voice":"",
   "view":"detail",
   "photo_hint":"",
   "image_search":""
  }}
 ]
}}
"""

    data = gemini_json(prompt, temperature=0.7, timeout=60)
    if not data or len(data.get("scenes", [])) != 5:
        log.warning("AI script failed; using article-grounded fallback.")
        return fallback_script(article, research)

    for scene in data["scenes"]:
        scene["voice"] = limit_scene(prep_spoken_text(scene.get("voice", "")))
        scene["photo_hint"] = clean_text(scene.get("photo_hint", ""))
        scene["image_search"] = clean_text(scene.get("image_search", ""))

        valid_views = {
            "front", "back", "detail", "wrist", "people",
            "workshop", "historical", "environment",
        }
        view = clean_text(scene.get("view", "detail")).lower()
        scene["view"] = view if view in valid_views else "detail"

        if not scene["image_search"]:
            scene["image_search"] = build_scene_query(article, research, scene)

    data["title"] = clean_text(data.get("title")) or article["title"]
    data["caption"] = clean_text(data.get("caption")) or article["title"]
    return data


def fallback_script(article, research=None):
    text = clean_text(article.get("text", ""))
    sentences = [
        s.strip() for s in re.split(r"(?<=[.!?])\s+", text)
        if len(s.strip()) > 20
    ]

    scenes = []
    for i in range(5):
        line = sentences[i] if i < len(sentences) else article["title"]
        line = limit_scene(line)
        scenes.append({
            "voice": line,
            "view": "detail" if i % 2 else "front",
            "photo_hint": article["title"],
            "image_search": build_scene_query(
                article,
                research or {},
                {
                    "voice": line,
                    "photo_hint": article["title"],
                    "view": "detail",
                },
            ),
        })

    return {
        "title": article["title"][:80],
        "caption": article["title"] + " #watches #horology #watchcollecting",
        "scenes": scenes,
    }


# ============================================================
# SCENE IMAGE SEARCH
# ============================================================

def build_scene_query(article, research, scene):
    """Build an exact watch + scene query from article research."""

    brand = clean_text(research.get("brand", ""))
    model = clean_text(research.get("model", ""))
    reference = clean_text(research.get("reference", ""))
    visual = clean_text(research.get("watch_visual_description", ""))
    hint = clean_text(scene.get("photo_hint", ""))
    narration = clean_text(scene.get("voice", ""))
    view = clean_text(scene.get("view", "detail"))

    exact_watch = " ".join(x for x in [brand, model, reference] if x).strip()
    article_title = clean_text(article.get("title", ""))

    view_queries = {
        "front": "front dial face straight on",
        "back": "caseback movement rear view",
        "detail": "macro detail close up",
        "wrist": "wrist wearing wrist shot",
        "people": "watchmaker collector portrait",
        "workshop": "watchmaking workshop watchmaker bench",
        "historical": "vintage archival photograph",
        "environment": "editorial location photograph",
    }

    view_phrase = view_queries.get(view, "editorial photograph")

    if exact_watch:
        return " ".join([
            exact_watch,
            hint,
            view_phrase,
            "photograph",
        ]).strip()

    return " ".join([
        article_title,
        hint,
        view_phrase,
        narration[:100],
        "photograph",
    ]).strip()


def ddg_image_search(query, limit=20):
    """Retrieve image candidates from DuckDuckGo Images."""
    results = []

    try:
        page = SESSION.get(
            "https://duckduckgo.com/",
            params={"q": query, "iax": "images", "ia": "images"},
            timeout=20,
        )
        page.raise_for_status()

        vqd_match = re.search(r'vqd=["\']?([^"\']+)["\']?', page.text)
        if not vqd_match:
            vqd_match = re.search(r"vqd=([^&\"']+)", page.text)
        if not vqd_match:
            log.warning("DDG image search token not found for: %s", query)
            return results

        vqd = vqd_match.group(1)

        response = SESSION.get(
            "https://duckduckgo.com/i.js",
            params={
                "l": "us-en",
                "o": "json",
                "q": query,
                "vqd": vqd,
                "f": ",,,,,",
                "p": "1",
            },
            headers={"Referer": "https://duckduckgo.com/"},
            timeout=25,
        )
        response.raise_for_status()
        data = response.json()

        for item in data.get("results", []):
            image_url = item.get("image") or item.get("url")
            if not image_url or not is_photo_url(image_url):
                continue

            metadata = " ".join([
                str(item.get("title", "")),
                str(item.get("alt", "")),
                str(item.get("source", "")),
                str(item.get("url", "")),
                query,
            ])

            results.append({
                "url": image_url,
                "meta": clean_text(metadata).lower(),
                "is_hero": False,
                "source": item.get("url", ""),
            })

            if len(results) >= limit:
                break

    except Exception as exc:
        log.warning("Image search failed for '%s': %s", query, exc)

    return results


def build_scene_queries(article, research, scene):
    """Multiple targeted searches rather than one broad search."""
    exact = " ".join([
        clean_text(research.get("brand", "")),
        clean_text(research.get("model", "")),
        clean_text(research.get("reference", "")),
    ]).strip()

    hint = clean_text(scene.get("photo_hint", ""))
    requested = clean_text(scene.get("image_search", ""))
    view = clean_text(scene.get("view", "detail"))
    title = clean_text(article.get("title", ""))

    queries = []

    if requested:
        queries.append(requested)

    if exact:
        queries.append(f"{exact} {hint} {view} photograph".strip())
        queries.append(f"{exact} {view} high resolution")
    else:
        queries.append(f"{title} {hint} {view} photograph")

    for extra in research.get("search_terms", [])[:4]:
        if extra:
            queries.append(f"{exact or title} {clean_text(extra)} {hint}")

    unique = []
    seen = set()
    for q in queries:
        q = re.sub(r"\s+", " ", q).strip()
        if q and q.lower() not in seen:
            seen.add(q.lower())
            unique.append(q)

    return unique[:5]
def analyze_article_images_for_scenes(article, research, scenes):
    """
    Inspect article photos first and map the best photo to each scene.
    Photos can be reused across scenes.
    Returns: {scene_number: image_url}
    """
    images = []
    candidates = article.get("images", [])[:ARTICLE_IMAGE_LIMIT]

    log.info("ANALYZING ARTICLE PHOTOS FIRST (%d candidates)", len(candidates))

    for idx, item in enumerate(candidates, 1):
        url = item.get("url", "")
        if not url:
            continue

        try:
            response = SESSION.get(url, timeout=20)
            if not response.ok or len(response.content) < 10000:
                continue

            image = load_image_bytes(response.content)
            if not is_usable_photo(image):
                continue

            image.thumbnail((768, 768), Image.Resampling.LANCZOS)
            images.append({
                "url": url,
                "meta": item.get("meta", ""),
                "image": image.copy(),
            })

        except Exception as exc:
            log.warning("Article photo download failed: %s", exc)

    if not images:
        log.warning("No usable article photos available.")
        return {}

    if not GEMINI_KEY:
        log.warning("No Gemini key; article photo matching unavailable.")
        return {}

    scene_context = [
        {
            "scene": i + 1,
            "voice": s.get("voice", ""),
            "visual": s.get("photo_hint", ""),
            "view": s.get("view", ""),
        }
        for i, s in enumerate(scenes[:5])
    ]

    prompt = f"""
You are the visual editor for THE CHRONO ARCHIVE.

The article's own photographs are provided below.
Inspect EVERY image carefully before deciding which scene it can illustrate.

ARTICLE:
{article.get('title', '')}

ARTICLE URL:
{article.get('url', '')}

ARTICLE SUMMARY:
{research.get('article_summary', '')}

WATCH IDENTITY:
Brand: {research.get('brand', '')}
Model: {research.get('model', '')}
Reference: {research.get('reference', '')}
Visual description: {research.get('watch_visual_description', '')}

SCENES:
{json.dumps(scene_context, ensure_ascii=False, indent=2)}

The images are provided in order. Image 1 is the first attached image,
Image 2 is the second, etc.

TASK:
- Match article photos to the scenes they genuinely illustrate.
- Prefer the article's actual photography over external images.
- A finished watch photograph can cover a product scene.
- A wrist shot can cover a wearing/wrist scene.
- A workshop image can cover a maker/workshop scene.
- A dial, movement, caseback, engraving, or detail image should be matched
  to scenes describing that detail.
- A single image MAY be assigned to multiple scenes if it genuinely works
  for all of them.
- Do not force an image into a scene where it does not fit.
- Do not assume an image shows a feature you cannot see.
- Ignore irrelevant, duplicate, promotional, or low-quality photos.

For every scene, select the best matching article image, or none.

Score:
100 = perfect scene match
90 = excellent match
70 = good and clearly usable
below 70 = do not use

Return JSON ONLY:
{{
  "matches": [
    {{
      "scene": 1,
      "image": 1,
      "score": 95,
      "reason": "brief reason"
    }}
  ]
}}

Use image numbers starting at 1.
Do not invent image numbers.
"""

    try:
        verdict = gemini_json(
            prompt,
            temperature=0.1,
            timeout=90,
            images=[item["image"] for item in images],
        )

        if not verdict:
            log.warning("Article-photo AI matching failed.")
            return {}

        selected = {}

        for match in verdict.get("matches", []):
            try:
                scene_num = int(match.get("scene", 0))
                image_num = int(match.get("image", 0))
                score = int(match.get("score", 0))
                reason = str(match.get("reason", ""))

                if (
                    1 <= scene_num <= len(scenes)
                    and 1 <= image_num <= len(images)
                    and score >= ARTICLE_IMAGE_MIN_SCORE
                ):
                    selected[scene_num] = images[image_num - 1]["url"]

                    log.info(
                        "ARTICLE PHOTO MATCH: scene=%d image=%d score=%d | %s",
                        scene_num, image_num, score, reason,
                    )

            except (TypeError, ValueError):
                continue

        log.info(
            "ARTICLE PHOTOS COVER %d/%d scenes",
            len(selected), len(scenes),
        )
        return selected

    except Exception as exc:
        log.warning("Article image analysis failed: %s", exc)
        return {}


def search_scene_images(article, research, scene):
    """Search external images only when article images don't cover the scene."""
    candidates = []
    seen = set()

    queries = build_scene_queries(article, research, scene)

    for query in queries:
        log.info("EXTERNAL IMAGE SEARCH: %s", query)
        found = ddg_image_search(query, limit=15)

        for item in found:
            url = item.get("url", "")
            if url and url not in seen:
                seen.add(url)
                candidates.append(item)

        if len(candidates) >= MAX_IMAGES_PER_SCENE:
            break

    log.info("External search found %d candidates", len(candidates))
    return candidates[:MAX_IMAGES_PER_SCENE]


# ============================================================
# IMAGE CANDIDATE FILTERING + GEMINI VISUAL JUDGE
# ============================================================

def metadata_score(item, article, research, scene):
    meta = clean_text(item.get("meta", "")).lower()
    url = item.get("url", "").lower()

    score = 0
    brand = clean_text(research.get("brand", "")).lower()
    model = clean_text(research.get("model", "")).lower()
    ref = clean_text(research.get("reference", "")).lower()
    hint = clean_text(scene.get("photo_hint", "")).lower()

    for phrase, pts in [
        (brand, 20), (model, 35), (ref, 45), (hint, 15),
    ]:
        if phrase and phrase in meta:
            score += pts

    if item.get("is_hero"):
        score += 8

    if any(term in meta or term in url for term in BAD_IMAGE_TERMS):
        score -= 100

    return score


def is_usable_photo(image):
    w, h = image.size
    if w < 360 or h < 260:
        return False
    if w > h * 2.3 and h < 500:
        return False
    return True


def is_mostly_white_cutout(image):
    small = image.resize((64, 64), Image.Resampling.BILINEAR)
    pixels = list(small.getdata())
    bright = sum(1 for r, g, b in pixels if r > 242 and g > 242 and b > 242)
    return bright / max(1, len(pixels)) > 0.52


def load_image_bytes(raw):
    with Image.open(io.BytesIO(raw)) as image:
        image.load()
        return ImageOps.exif_transpose(image.copy())


def make_backdrop(path, seed=0):
    palettes = [(13, 16, 22), (20, 17, 15), (12, 19, 24)]
    image = Image.new("RGB", (WIDTH, HEIGHT), palettes[seed % len(palettes)])
    draw = ImageDraw.Draw(image)
    draw.rectangle((76, 280, WIDTH - 76, HEIGHT - 280), outline=(49, 54, 64), width=2)
    draw.line((190, 1510, WIDTH - 190, 1510), fill=(184, 145, 75), width=3)
    image.save(path, "JPEG", quality=94)


def compose_photo(source, output, variant=0):
    """Full-screen cinematic crop and editorial background."""
    source = ImageOps.exif_transpose(source).convert("RGB")

    if is_mostly_white_cutout(source):
        mx = int(source.width * 0.07)
        my = int(source.height * 0.07)
        if source.width - 2 * mx > 240 and source.height - 2 * my > 240:
            source = source.crop((mx, my, source.width - mx, source.height - my))

    aspect = source.width / max(1, source.height)

    if aspect <= 0.80:
        canvas = ImageOps.fit(
            source, (WIDTH, HEIGHT),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.4),
        )
    else:
        bg = ImageOps.fit(source, (WIDTH, HEIGHT), Image.Resampling.LANCZOS)
        bg = bg.filter(ImageFilter.GaussianBlur(40))
        bg = Image.blend(bg, Image.new("RGB", (WIDTH, HEIGHT), (8, 10, 14)), 0.70)

        fh = int(min(1500, max(1000, WIDTH / aspect)))
        fg = ImageOps.fit(source, (WIDTH, fh), method=Image.Resampling.LANCZOS)

        mask = Image.new("L", (WIDTH, fh), 255)
        md = ImageDraw.Draw(mask)
        fade = 70
        for i in range(fade):
            a = int(255 * i / fade)
            md.line([(0, i), (WIDTH, i)], fill=a)
            md.line([(0, fh - 1 - i), (WIDTH, fh - 1 - i)], fill=a)

        canvas = bg
        y = max(120, min((HEIGHT - fh) // 2 - 120, HEIGHT - fh - 420))
        canvas.paste(fg, (0, y), mask)

    # Caption shadow.
    gh = 820
    grad = Image.new("L", (WIDTH, gh))
    gd = ImageDraw.Draw(grad)
    for yy in range(gh):
        gd.line([(0, yy), (WIDTH, yy)], fill=int(205 * (yy / gh) ** 1.6))
    canvas.paste(
        Image.new("RGB", (WIDTH, gh), (6, 8, 12)),
        (0, HEIGHT - gh), grad,
    )

    th = 340
    top_grad = Image.new("L", (WIDTH, th))
    td = ImageDraw.Draw(top_grad)
    for yy in range(th):
        td.line([(0, yy), (WIDTH, yy)], fill=int(150 * (1 - yy / th) ** 1.5))
    canvas.paste(
        Image.new("RGB", (WIDTH, th), (6, 8, 12)),
        (0, 0), top_grad,
    )

    canvas.save(output, "JPEG", quality=95)


def judge_image_with_gemini(image_path, article, research, scene):
    """Gemini evaluates the actual downloaded image against the full story."""
    if not GEMINI_KEY:
        return {"score": 50, "reason": "No Gemini key; image verification disabled."}

    try:
        image = load_image_bytes(Path(image_path).read_bytes())
        image.thumbnail((900, 900), Image.Resampling.LANCZOS)

        prompt = f"""
You are a STRICT image editor for THE CHRONO ARCHIVE.

You have the COMPLETE ARTICLE CONTEXT and the specific scene this image is meant
to illustrate. Judge the actual image, not its filename or search metadata.

ARTICLE TITLE:
{article['title']}

ARTICLE URL:
{article['url']}

FULL ARTICLE SUMMARY:
{research.get('article_summary', '')}

EXACT WATCH IDENTITY:
Brand: {research.get('brand', '')}
Model: {research.get('model', '')}
Reference: {research.get('reference', '')}
Dial: {research.get('dial', '')}
Visual description: {research.get('watch_visual_description', '')}

ARTICLE VISUAL FACTS:
{json.dumps(research.get('visual_facts', []), ensure_ascii=False)}

SCENE NARRATION:
{scene.get('voice', '')}

SCENE VISUAL HINT:
{scene.get('photo_hint', '')}

SCENE VIEW:
{scene.get('view', '')}

SEARCH QUERY USED:
{scene.get('image_search', '')}

Score the candidate from 0 to 100.

100 = ideal image: exactly the correct watch/subject and excellent match to
the particular scene, angle, visual detail and narration.

90 = excellent, correct subject, strongly relevant.

75 = clearly relevant and usable, with minor mismatches.

50 = relevant topic but weak visual match.

30 = watch image, but generic or uncertain subject.

0 = unrelated, incorrect watch, wrong subject, misleading, unusable.

STRICT PENALTIES:
- If the watch identity is clearly wrong: maximum score 15.
- If a different brand/model is shown: maximum 10.
- If it shows a generic watch with no evidence it is the article's watch: maximum 40.
- If the image is unrelated to the narration: maximum 25.
- If the scene requests a person/workshop/history but the image is a watch cutout: maximum 35.
- If blurry, tiny, badly cropped, graphic, watermarked or low quality: maximum 35.
- Never assume a watch is the correct model just because it looks similar.
- Be conservative if you cannot identify the watch.
- Don't reject an image solely because the requested angle differs slightly if it is
  clearly the same exact watch and visually useful.

Return JSON only:
{{
 "score": 0,
 "correct_subject": false,
 "scene_match": false,
 "image_quality": false,
 "reason": "brief explanation"
}}
"""

        verdict = gemini_json(prompt, temperature=0.1, timeout=40, images=[image])
        if not verdict:
            return {"score": 0, "reason": "Gemini visual check failed."}

        score = max(0, min(100, int(verdict.get("score", 0))))

        # Fail-closed caps.
        if not verdict.get("correct_subject"):
            score = min(score, 15)
        if not verdict.get("scene_match"):
            score = min(score, 35)
        if not verdict.get("image_quality"):
            score = min(score, 35)

        verdict["score"] = score
        log.info(
            "VISION SCORE: %d | %s",
            score,
            verdict.get("reason", ""),
        )
        return verdict

    except Exception as exc:
        log.warning("Vision judge error: %s", exc)
        return {"score": 0, "reason": str(exc)}


# ============================================================
# IMAGE PICKER — ARTICLE FIRST, WEB SEARCH, AI JUDGE
# ============================================================

def download_scene_image(
    article,
    research,
    scene,
    output,
    used_urls,
    verified_cache,
    seed,
    article_image_url="",
):
    """
    Scene image selection priority:

    1. Use Gemini-selected article photo.
    2. Only if article photo fails or no match exists, search externally.
    3. Judge external candidates with Gemini.
    4. Stop immediately when an external candidate scores >= 90.
    5. If external search fails, try remaining article images.
    6. Final fallback: designed backdrop.
    """

    # --------------------------------------------------------
    # PRIORITY 1 — GEMINI-SELECTED ARTICLE PHOTO
    # --------------------------------------------------------

    if article_image_url:
        log.info(
            "USING GEMINI-SELECTED ARTICLE PHOTO: %s",
            article_image_url,
        )

        try:
            response = SESSION.get(article_image_url, timeout=25)

            if response.ok and len(response.content) >= 10000:
                raw = response.content
                src = load_image_bytes(raw)

                if is_usable_photo(src):
                    compose_photo(src, output, variant=seed % 5)
                    used_urls.add(article_image_url)

                    log.info(
                        "ARTICLE PHOTO SELECTED — external search skipped."
                    )
                    return article_image_url

        except Exception as exc:
            log.warning(
                "Article photo download failed; external fallback: %s",
                exc,
            )

    # --------------------------------------------------------
    # PRIORITY 2 — EXTERNAL SEARCH
    # Only scenes not covered by a suitable article photo reach here.
    # --------------------------------------------------------

    log.info(
        "NO SUITABLE ARTICLE PHOTO — STARTING EXTERNAL SEARCH"
    )

    candidates = search_scene_images(article, research, scene)
    candidates.sort(
        key=lambda item: metadata_score(item, article, research, scene),
        reverse=True,
    )

    best = None
    best_score = -1
    best_reason = ""

    max_judged = min(25, len(candidates))

    for idx, item in enumerate(candidates[:max_judged], 1):
        url = item.get("url", "")

        if not url or not is_photo_url(url):
            continue

        if verified_cache.get(url, {}).get("score", 0) < 0:
            continue

        try:
            response = SESSION.get(url, timeout=25)

            if not response.ok or len(response.content) < 12000:
                continue

            raw = response.content
            src = load_image_bytes(raw)

            if not is_usable_photo(src):
                continue

            candidate_path = output.with_name(
                f"candidate_{seed}_{idx}.jpg"
            )
            src.convert("RGB").save(
                candidate_path,
                "JPEG",
                quality=92,
            )

            verdict = judge_image_with_gemini(
                candidate_path,
                article,
                research,
                scene,
            )

            candidate_path.unlink(missing_ok=True)

            score = int(verdict.get("score", 0))
            reason = verdict.get("reason", "")

            verified_cache[url] = {
                "score": score,
                "reason": reason,
            }

            log.info(
                "CANDIDATE %d/%d: score=%d | %s",
                idx,
                max_judged,
                score,
                reason,
            )

            adjusted_score = score

            if url in used_urls:
                adjusted_score -= 8

            if adjusted_score > best_score:
                best_score = adjusted_score
                best = (url, raw)
                best_reason = reason

            # EARLY STOP: score >= 90 means stop judging immediately.
            if score >= EXTERNAL_EARLY_STOP_SCORE:
                log.info(
                    "EARLY STOP: candidate scored %d/100 (threshold %d).",
                    score,
                    EXTERNAL_EARLY_STOP_SCORE,
                )

                best_score = adjusted_score
                best = (url, raw)
                best_reason = reason
                break

        except Exception as exc:
            log.warning(
                "Candidate download/judge failed: %s",
                exc,
            )
            continue

    # --------------------------------------------------------
    # SELECT THE BEST EXTERNAL IMAGE
    # --------------------------------------------------------

    if best and best_score >= VISION_MIN_SCORE:
        url, raw = best
        src = load_image_bytes(raw)

        compose_photo(src, output, variant=seed % 5)
        used_urls.add(url)

        log.info(
            "SELECTED EXTERNAL IMAGE score=%d | %s",
            best_score,
            best_reason,
        )
        return url

    # --------------------------------------------------------
    # PRIORITY 3 — ARTICLE IMAGE FALLBACK
    # --------------------------------------------------------

    log.warning(
        "External search unsuccessful (best=%d). "
        "Trying remaining article photos.",
        best_score,
    )

    article_candidates = article.get("images", [])
    article_candidates.sort(
        key=lambda item: metadata_score(item, article, research, scene),
        reverse=True,
    )

    for item in article_candidates[:12]:
        url = item.get("url", "")

        if not url or not is_photo_url(url):
            continue

        try:
            response = SESSION.get(url, timeout=20)

            if not response.ok or len(response.content) < 12000:
                continue

            src = load_image_bytes(response.content)

            if not is_usable_photo(src):
                continue

            temp = output.with_name(f"fallback_{seed}.jpg")
            src.convert("RGB").save(temp, "JPEG", quality=90)

            verdict = judge_image_with_gemini(
                temp,
                article,
                research,
                scene,
            )

            temp.unlink(missing_ok=True)

            if verdict.get("score", 0) >= 60:
                compose_photo(src, output, variant=seed % 5)
                used_urls.add(url)

                log.info("Selected article fallback image: %s", url)
                return url

        except Exception as exc:
            log.warning("Fallback image failed: %s", exc)

    # --------------------------------------------------------
    # PRIORITY 4 — BACKDROP
    # --------------------------------------------------------

    log.error(
        "No usable image found for scene. Using designed backdrop."
    )
    make_backdrop(output, seed)
    return ""


# ============================================================
# TTS
# ============================================================

def tts_mp3(text, output):
    spoken = prep_spoken_text(text)
    output.unlink(missing_ok=True)

    voices = []
    for voice in EDGE_VOICES:
        if voice and voice not in voices:
            voices.append(voice)

    for voice in voices:
        for attempt in range(2):
            try:
                cmd = [
                    "edge-tts",
                    "--voice", voice,
                    "--text", spoken,
                    "--write-media", str(output),
                ]
                if TTS_RATE:
                    cmd.append(f"--rate={TTS_RATE}")
                if TTS_PITCH:
                    cmd.append(f"--pitch={TTS_PITCH}")

                run(cmd, timeout=90)
                if output.exists() and output.stat().st_size > 1000:
                    return

            except Exception as exc:
                log.warning("TTS %s attempt %d: %s", voice, attempt + 1, exc)
                time.sleep(2)

    log.error("TTS failed; creating silent audio fallback.")
    run([
        "ffmpeg", "-y", "-f", "lavfi", "-i",
        "anullsrc=r=44100:cl=stereo", "-t", "6",
        "-c:a", "libmp3lame", "-b:a", "128k", str(output),
    ], timeout=30)


def audio_duration(mp3):
    result = subprocess.run(
        ["ffmpeg", "-i", str(mp3)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=30,
    )
    match = re.search(
        r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)",
        result.stderr,
    )
    if not match:
        return 8.0
    return max(
        2.0,
        int(match.group(1)) * 3600
        + int(match.group(2)) * 60
        + float(match.group(3)),
    )


def pick_local_music_track():
    if not MUSIC_DIR.exists():
        return None
    tracks = [
        p for p in MUSIC_DIR.iterdir()
        if p.is_file()
        and p.suffix.lower() in {
            ".mp3", ".wav", ".m4a", ".ogg", ".flac",
        }
    ]
    return random.choice(tracks) if tracks else None


# ============================================================
# SUBTITLES
# ============================================================

def ass_time(sec):
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
    cs = int((sec - int(sec)) * 100)
    return f"{h}:{m:02}:{s:02}.{cs:02}"


def caption_chunks(text, max_words=4):
    chunks, current = [], []
    for word in text.split():
        current.append(word)
        if len(current) >= max_words or re.search(r"[.,!?;:]$", word):
            chunks.append(" ".join(current))
            current = []
    if current:
        chunks.append(" ".join(current))
    return chunks or [text]


def write_ass(text, dur, out_ass):
    chunks = caption_chunks(text, max_words=4)
    total_words = max(1, len(text.split()))
    events = []

    pos = 0
    for chunk in chunks:
        count = len(chunk.split())
        t0 = dur * pos / total_words
        t1 = dur * (pos + count) / total_words
        pos += count

        safe = (
            chunk.replace("\\", "\\\\")
            .replace("{", "\\{")
            .replace("}", "\\}")
        )
        events.append(
            f"Dialogue: 0,{ass_time(t0)},{ass_time(t1)},Caption,,0,0,0,,"
            f"{{\\fad(50,50)\\fscx95\\fscy95\\t(0,120,\\fscx100\\fscy100)}}{safe}"
        )

    events.append(
        f"Dialogue: 0,{ass_time(0)},{ass_time(dur)},Brand,,0,0,0,,"
        "THE CHRONO ARCHIVE"
    )

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        "PlayResX: 1080\n"
        "PlayResY: 1920\n"
        "WrapStyle: 2\n"
        "\n[V4+ Styles]\n"
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,"
        "OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,"
        "ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,"
        "MarginR,MarginV,Encoding\n"
        "Style: Caption,DejaVu Sans,66,&H00FFFFFF,&H0000FFFF,&H00101010,"
        "&H99000000,1,0,0,0,100,100,0,0,1,5,2,2,90,90,340,1\n"
        "Style: Brand,DejaVu Serif,32,&H005AA1C8,&H0000FFFF,&H00101010,"
        "&H00000000,1,0,0,0,100,100,8,0,1,3,0,8,60,60,150,1\n"
        "\n[Events]\n"
        "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
    )

    out_ass.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


# ============================================================
# VIDEO RENDERING
# ============================================================

def render_scene_clip(
    jpg_path, mp3_path, ass_path, dur, out_mp4, idx, music_track=None
):
    total_frames = max(1, int(round(dur * FPS)))
    denom = max(1, total_frames - 1)

    if idx % 2:
        zoom_expr = f"1.0+0.045*(1-cos(PI*on/{denom}))/2"
        x_expr = f"(iw-iw/zoom)*(0.40+0.20*on/{denom})"
    else:
        zoom_expr = f"1.045-0.045*(1-cos(PI*on/{denom}))/2"
        x_expr = "(iw-iw/zoom)/2"

    y_expr = "(ih-ih/zoom)/2"

    vf = (
        f"scale=4320:-2:flags=lanczos,"
        f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':"
        f"d={total_frames}:s={WIDTH}x{HEIGHT}:fps={FPS},"
        f"subtitles={ass_path.as_posix()},format=yuv420p,setsar=1"
    )

    fade_out_start = max(0.0, dur - 0.9)
    gain = max(0.02, min(0.65, MUSIC_GAIN))

    inputs = ["-loop", "1", "-i", str(jpg_path), "-i", str(mp3_path)]

    if music_track:
        inputs.extend(["-stream_loop", "-1", "-i", str(music_track)])
        audio_filter = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:"
            f"channel_layouts=stereo,volume=1.08[voice];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates=44100:"
            f"channel_layouts=stereo,atrim=0:{dur:.3f},"
            f"asetpts=PTS-STARTPTS,volume={gain:.3f},"
            f"afade=t=in:st=0:d=0.7,"
            f"afade=t=out:st={fade_out_start:.3f}:d=0.9[music];"
            f"[voice][music]amix=inputs=2:duration=first:normalize=0,"
            f"{LOUDNORM}[aout]"
        )
    else:
        chord = (
            "0.035*sin(2*PI*110*t)+"
            "0.025*sin(2*PI*164.81*t)+"
            "0.020*sin(2*PI*246.94*t)+"
            "0.012*sin(2*PI*329.63*t)"
        )
        audio_filter = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:"
            f"channel_layouts=stereo,volume=1.08[voice];"
            f"aevalsrc='{chord}':s=44100:c=stereo:d={dur:.3f},"
            f"lowpass=f=480,volume={gain},"
            f"afade=t=in:st=0:d=0.7,"
            f"afade=t=out:st={fade_out_start:.3f}:d=0.9[music];"
            f"[voice][music]amix=inputs=2:duration=first:normalize=0,"
            f"{LOUDNORM}[aout]"
        )

    run([
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", f"{vf}[vout];{audio_filter}",
        "-map", "[vout]",
        "-map", "[aout]",
        "-t", f"{dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-shortest", str(out_mp4),
    ], timeout=300)


def concat_clips_with_xfade(clips, durations, out_mp4):
    if not clips:
        raise RuntimeError("No scene clips to concatenate.")

    if len(clips) == 1:
        run([
            "ffmpeg", "-y", "-i", str(clips[0]),
            "-af", LOUDNORM,
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
            "-movflags", "+faststart", str(out_mp4),
        ], timeout=240)
        return

    transitions = ["fade", "wipeleft", "smoothleft", "fade"]
    inputs = []
    for clip in clips:
        inputs.extend(["-i", str(clip)])

    parts = []
    v_prev = "[0:v]"
    a_prev = "[0:a]"
    elapsed = durations[0]

    for i in range(1, len(clips)):
        d = min(XFADE_SEC, durations[i - 1] * 0.2, durations[i] * 0.2)
        offset = max(0.0, elapsed - d)
        v_next = f"[v{i}]"
        a_next = f"[a{i}]"
        transition = transitions[(i - 1) % len(transitions)]

        parts.append(
            f"{v_prev}[{i}:v]xfade=transition={transition}:"
            f"duration={d:.3f}:offset={offset:.3f},format=yuv420p{v_next}"
        )
        parts.append(
            f"{a_prev}[{i}:a]acrossfade=d={d:.3f}:c1=tri:c2=tri{a_next}"
        )

        v_prev = v_next
        a_prev = a_next
        elapsed = offset + durations[i]

    parts.append(f"{a_prev}{LOUDNORM}[aout]")

    run([
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", ";".join(parts),
        "-map", v_prev,
        "-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart", str(out_mp4),
    ], timeout=360)


# ============================================================
# GITHUB RELEASE
# ============================================================

def upload_release_asset(file_path):
    if not (GH_TOKEN and REPO):
        return ""

    path = Path(file_path)
    env = os.environ.copy()
    env["GH_TOKEN"] = GH_TOKEN

    run([
        "gh", "release", "upload", "latest-reel", str(path),
        "--repo", REPO, "--clobber",
    ], timeout=120)

    return f"https://github.com/{REPO}/releases/download/latest-reel/{path.name}"


# ============================================================
# INSTAGRAM
# ============================================================

def publish_reel_to_instagram(video_url, caption):
    if not (PUBLISH and IG_USER_ID and IG_TOKEN and video_url):
        log.info("Instagram Reel publishing skipped.")
        return

    create = SESSION.post(
        f"{GRAPH_API_BASE}/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption[:2200],
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
        timeout=40,
    )
    if not create.ok:
        raise RuntimeError(
            f"Instagram Reel container failed: {create.status_code} {create.text}"
        )

    creation_id = create.json().get("id")
    if not creation_id:
        raise RuntimeError("Instagram returned no Reel creation ID.")

    for _ in range(36):
        time.sleep(10)
        status = SESSION.get(
            f"{GRAPH_API_BASE}/{creation_id}",
            params={"fields": "status_code", "access_token": IG_TOKEN},
            timeout=25,
        )
        status.raise_for_status()
        code = status.json().get("status_code")

        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError(f"Instagram Reel processing error: {status.text}")
    else:
        raise RuntimeError("Instagram Reel processing timed out.")

    publish = SESSION.post(
        f"{GRAPH_API_BASE}/{IG_USER_ID}/media_publish",
        data={"creation_id": creation_id, "access_token": IG_TOKEN},
        timeout=40,
    )
    publish.raise_for_status()
    log.info("PUBLISHED REEL: %s", publish.json())


def check_instagram_token():
    global PUBLISH

    if not (PUBLISH and IG_USER_ID and IG_TOKEN):
        return True

    try:
        response = SESSION.get(
            f"{GRAPH_API_BASE}/{IG_USER_ID}",
            params={"fields": "id", "access_token": IG_TOKEN},
            timeout=20,
        )
        if response.ok:
            return True
        message = response.text[:500]

    except Exception as exc:
        log.warning("Instagram token check failed: %s", exc)
        return True

    log.error("Instagram token rejected: %s", message)
    PUBLISH = False
    return False


# ============================================================
# REEL ORCHESTRATION
# ============================================================

def choose_article(candidates, picked_urls, topic_query=""):
    used = load_used()
    q = clean_text(topic_query).lower()

    if q.startswith("http://") or q.startswith("https://"):
        return {"title": "Selected article", "url": q, "summary": ""}

    def score(candidate):
        blob = " ".join([
            candidate.get("title", ""),
            candidate.get("summary", ""),
            candidate.get("url", ""),
        ]).lower()

        s = 0
        if q and q in blob:
            s += 100
        for term in re.findall(r"[a-z0-9]{2,}", q):
            if term in blob:
                s += 10

        if candidate.get("url") in picked_urls:
            s -= 10000
        if candidate.get("url") in used:
            s -= 30

        return s

    ranked = sorted(candidates, key=score, reverse=True)

    if q:
        for candidate in ranked:
            if candidate.get("url") not in picked_urls and score(candidate) > 0:
                return candidate

    fresh = [
        c for c in ranked
        if c.get("url") not in used and c.get("url") not in picked_urls
    ]
    available = fresh or [
        c for c in ranked if c.get("url") not in picked_urls
    ] or ranked

    if not available:
        raise RuntimeError("No articles found.")

    return random.choice(available[:min(12, len(available))])


def build_single_reel(candidates, picked_urls, batch_idx, total_reels):
    candidate = choose_article(candidates, picked_urls, TOPIC_QUERY)

    article = scrape_article(candidate)
    if article.get("url"):
        picked_urls.add(article["url"])
        save_used(article["url"])

    if len(article.get("text", "")) < 200:
        log.warning("Article is short; proceeding with available content.")

    # --------------------------------------------------------
    # CRITICAL ORDER:
    # READ FULL ARTICLE -> ANALYZE -> WRITE SCRIPT -> MATCH ARTICLE PHOTOS
    # -> EXTERNAL SEARCH ONLY FOR UNCOVERED SCENES
    # --------------------------------------------------------

    log.info("=" * 70)
    log.info("READING AND ANALYZING FULL ARTICLE")
    log.info("TITLE: %s", article["title"])
    log.info("URL: %s", article["url"])
    log.info("ARTICLE TEXT LENGTH: %d", len(article.get("text", "")))
    log.info("=" * 70)

    research = analyze_entire_article(article)

    (WORK / "last_article_analysis.json").write_text(
        json.dumps(research, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    log.info("ARTICLE ANALYSIS COMPLETE")
    log.info("SUBJECT: %s", research.get("primary_subject"))
    log.info(
        "WATCH: %s %s %s",
        research.get("brand"),
        research.get("model"),
        research.get("reference"),
    )

    # Scriptwriter receives article text AND full research.
    script = generate_script(article, research, topic_query=TOPIC_QUERY)

    # --------------------------------------------------------
    # ARTICLE IMAGES ARE ANALYZED AND MATCHED FIRST
    # --------------------------------------------------------

    article_image_matches = analyze_article_images_for_scenes(
        article,
        research,
        script["scenes"][:5],
    )

    log.info(
        "ARTICLE PHOTO COVERAGE: %d/5 scenes",
        len(article_image_matches),
    )

    for scene_num, image_url in article_image_matches.items():
        log.info(
            "ARTICLE PHOTO ASSIGNED: scene %d -> %s",
            scene_num,
            image_url,
        )

    music_track = pick_local_music_track()

    run_id = hashlib.sha256(
        f"{datetime.now(timezone.utc).isoformat()}-{batch_idx}-{article['url']}".encode()
    ).hexdigest()[:10]

    scene_dir = WORK / run_id
    scene_dir.mkdir(parents=True, exist_ok=True)

    used_urls = set()
    verified_cache = {}
    scene_mp4s = []
    scene_durs = []

    for idx, scene in enumerate(script["scenes"][:5], 1):
        voice = str(scene.get("voice") or "").strip()
        view = clean_text(scene.get("view", "detail"))
        hint = clean_text(scene.get("photo_hint", ""))
        search_query = clean_text(scene.get("image_search", ""))

        if not voice:
            voice = article["title"]

        log.info("=" * 60)
        log.info("SCENE %d/5", idx)
        log.info("VOICE: %s", voice)
        log.info("VISUAL: %s", hint)
        log.info("SEARCH: %s", search_query)
        log.info("=" * 60)

        mp3 = scene_dir / f"scene_{idx}.mp3"
        jpg = scene_dir / f"scene_{idx}.jpg"
        ass = scene_dir / f"scene_{idx}.ass"
        mp4 = scene_dir / f"scene_{idx}.mp4"

        # Generate voice first so scene duration is known.
        tts_mp3(voice, mp3)
        dur = audio_duration(mp3)

        # Article photo is supplied directly if Gemini found a match.
        # External searching is skipped inside download_scene_image
        # whenever the selected article image successfully downloads.
        download_scene_image(
            article,
            research,
            scene,
            jpg,
            used_urls,
            verified_cache,
            seed=idx + batch_idx,
            article_image_url=article_image_matches.get(idx, ""),
        )

        write_ass(voice, dur, ass)
        render_scene_clip(
            jpg, mp3, ass, dur, mp4, idx, music_track=music_track
        )

        scene_mp4s.append(mp4)
        scene_durs.append(dur)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    filename = f"{stamp}-b{batch_idx + 1}-chrono-reel.mp4"
    final_mp4 = REELS / filename

    concat_clips_with_xfade(scene_mp4s, scene_durs, final_mp4)

    caption = str(script.get("caption") or article["title"]).strip()

    metadata = {
        "mode": "reel",
        "batch_index": batch_idx + 1,
        "batch_total": total_reels,
        "topic_query": TOPIC_QUERY,
        "article_title": article["title"],
        "article_url": article["url"],
        "article_text": article["text"],
        "article_research": research,
        "script": script,
        "caption": caption,
        "scene_images": [
            {
                "scene": i + 1,
                "voice": script["scenes"][i].get("voice"),
                "hint": script["scenes"][i].get("photo_hint"),
                "image_search": script["scenes"][i].get("image_search"),
                "article_image_match": article_image_matches.get(i + 1, ""),
            }
            for i in range(len(script["scenes"]))
        ],
    }

    json_path = REELS / filename.replace(".mp4", ".json")
    json_path.write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    if PUBLISH and IG_USER_ID and IG_TOKEN:
        hosted_url = upload_release_asset(final_mp4)
        if not hosted_url and PUBLIC_REEL_BASE_URL:
            hosted_url = f"{PUBLIC_REEL_BASE_URL}/{filename}"
        publish_reel_to_instagram(hosted_url, caption)

    log.info(
        "FINISHED REEL %d/%d: %s",
        batch_idx + 1,
        total_reels,
        final_mp4,
    )
    return final_mp4


# ============================================================
# MAIN
# ============================================================

def main():
    WORK.mkdir(parents=True, exist_ok=True)
    REELS.mkdir(parents=True, exist_ok=True)

    if not GEMINI_KEY:
        log.warning(
            "GEMINI_KEY missing: article analysis and visual judging unavailable."
        )

    token_ok = check_instagram_token()

    candidates = fetch_candidates()
    if not candidates:
        raise RuntimeError("No Hodinkee articles discovered.")

    picked_urls = set()

    for i in range(REEL_COUNT):
        log.info(
            "GENERATING REEL %d/%d — topic=%r",
            i + 1,
            REEL_COUNT,
            TOPIC_QUERY,
        )

        build_single_reel(
            candidates,
            picked_urls,
            batch_idx=i,
            total_reels=REEL_COUNT,
        )

        if i + 1 < REEL_COUNT and PUBLISH and IG_USER_ID and IG_TOKEN:
            time.sleep(8)

    if not token_ok:
        log.error(
            "Reels were generated, but Instagram publishing was disabled "
            "due to invalid token."
        )


if __name__ == "__main__":
    main()
