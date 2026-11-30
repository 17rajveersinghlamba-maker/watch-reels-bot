#!/usr/bin/env python3
"""THE CHRONO ARCHIVE — Watch-story Reel + Grid generator.

REEL: Hodinkee article -> grounded 5-scene script -> AI vision image check
     -> neural TTS + subtle music bed -> full-bleed editorial render + crossfades
     -> loudness-normalised mix -> GitHub Release asset -> Instagram Reels publish.
GRID: 3x2 numbered watch grid (1080x1350) -> Wikimedia Commons photos
     -> Gemini vision check -> JPG + JSON -> optional Instagram IMAGE publish.
"""THE CHRONO ARCHIVE — Research-first watch Reel generator.

PIPELINE:
1. Discover a Hodinkee article.
2. Scrape the COMPLETE article text and images.
3. Gemini reads the entire article and extracts exact watch identities,
   factual details, visual characteristics, and a five-scene story.
4. Each scene gets its own targeted image searches.
5. Download multiple candidates per scene.
6. Gemini vision judges every candidate against the article + scene.
7. Select the best matching image, not simply the first result.
8. Edge TTS + music + captions + motion + crossfades.
9. Save Reel + JSON, upload to GitHub Release, optionally publish to Instagram.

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
@@ -20,13 +44,25 @@
import subprocess
import time
import xml.etree.ElementTree as ET

from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlparse
from urllib.parse import urljoin, urlparse, quote_plus

import requests
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps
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
@@ -35,92 +71,72 @@
USED_FILE = REELS / "used_articles.json"

GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
MODELS = ["gemini-flash-lite-latest", "gemini-2.5-flash", "gemini-flash-latest"]

MODELS = [
    "gemini-2.5-flash",
    "gemini-flash-latest",
    "gemini-flash-lite-latest",
]

CONTENT_MODE = os.getenv("CONTENT_MODE", "reel").strip().lower()
PUBLISH = os.getenv("PUBLISH", "true").strip().lower() != "false"
REEL_COUNT = max(1, min(10, int(os.getenv("REEL_COUNT", "1").strip() or "1")))
REEL_COUNT = max(1, min(10, int(os.getenv("REEL_COUNT", "1"))))
TOPIC_QUERY = os.getenv("TOPIC_QUERY", "").strip()

TTS_VOICE = os.getenv("TTS_VOICE", "en-US-AndrewNeural").strip()
TTS_RATE = os.getenv("TTS_RATE", "+3%").strip()
TTS_PITCH = os.getenv("TTS_PITCH", "-2Hz").strip()
MUSIC_GAIN = float(os.getenv("MUSIC_GAIN", "0.24").strip() or "0.24")
TTS_VOICE = os.getenv("TTS_VOICE", "en-US-AndrewNeural")
TTS_RATE = os.getenv("TTS_RATE", "+3%")
TTS_PITCH = os.getenv("TTS_PITCH", "-2Hz")
MUSIC_GAIN = float(os.getenv("MUSIC_GAIN", "0.20"))

EDGE_VOICES = [
    TTS_VOICE if "-" in TTS_VOICE else "en-US-AndrewNeural",
    TTS_VOICE,
"en-US-AndrewNeural",
"en-US-BrianNeural",
"en-US-ChristopherNeural",
"en-US-GuyNeural",
]

IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_ACCESS_TOKEN = os.getenv("IG_ACCESS_TOKEN", "").strip().strip('"').strip("'")
GRAPH_API_BASE = os.getenv("GRAPH_API_BASE", "https://graph.facebook.com/v27.0").rstrip("/")
IG_TOKEN = os.getenv("IG_TOKEN", "").strip().strip('"').strip("'")
GRAPH_API_BASE = os.getenv(
    "GRAPH_API_BASE", "https://graph.facebook.com/v27.0"
).rstrip("/")

PUBLIC_REEL_BASE_URL = os.getenv("PUBLIC_REEL_BASE_URL", "").strip().rstrip("/")
GH_TOKEN = os.getenv("GH_TOKEN", "").strip()
REPO = os.getenv("REPO", "").strip()

WIDTH, HEIGHT, FPS = 1080, 1920, 30
GW, GH = 1080, 1350
XFADE_SEC = 0.25
MIN_ARTICLE_CHARS = 250
LOUDNORM = "loudnorm=I=-14:TP=-1.5:LRA=11"

MAX_ARTICLE_TEXT = 18000
MAX_IMAGES_PER_SCENE = 35
VISION_MIN_SCORE = 72

BAD_IMAGE_TERMS = (
"logo", "avatar", "icon", "sprite", "author", "badge", "collage",
"comparison", "banner", "header", "sponsor", "promo", "newsletter",
    "shop-banner", "related", "placeholder", "recommended", "trending",
    "more-stories", "sidebar",
    "shop-banner", "related", "sidebar", "placeholder",
)

SKIP_STORY_TERMS = (
    "podcast", "business-of-watches", "business of watches", "talking watches",
    "newsletter", "gift-guide", "gift guide", "giveaway", "sweepstakes", "hodinkee-radio",
)

ROUNDUP_TERMS = (
    "roundup", "best watches", "watches we love", "week in watches",
    "auction", "results from", "what's in my bag", "what we're wearing",
    "podcast", "business-of-watches", "business of watches",
    "talking watches", "newsletter", "gift-guide", "gift guide",
    "giveaway", "sweepstakes", "hodinkee-radio",
)

NON_RASTER_EXTS = (
".pdf", ".djvu", ".tif", ".tiff", ".svg", ".webm", ".ogg",
".ogv", ".mp3", ".mp4", ".wav", ".flac", ".avi", ".mov",
)

SERIF = "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"
SANS = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
G_BG, G_GOLD, G_INK, G_WHITE = (27, 21, 17), (200, 161, 90), (27, 21, 17), (245, 238, 225)

GRID_THEMES = {
    "6 dress watches that never age": [
        ("Cartier", "Tank Must"), ("Jaeger-LeCoultre", "Reverso"), ("Patek Philippe", "Calatrava"),
        ("Vacheron Constantin", "Patrimony"), ("A. Lange & Sohne", "Saxonia"), ("Piaget", "Altiplano"),
        ("Omega", "De Ville"), ("Nomos", "Tangente"),
    ],
    "6 steel sports icons, ranked by obsession": [
        ("Rolex", "Submariner"), ("Audemars Piguet", "Royal Oak"), ("Patek Philippe", "Nautilus"),
        ("Omega", "Speedmaster"), ("Tudor", "Black Bay"), ("IWC", "Ingenieur"),
        ("Cartier", "Santos"), ("Grand Seiko", "Snowflake"),
    ],
    "6 watches collectors quietly chase": [
        ("F.P. Journe", "Chronometre Bleu"), ("Jaeger-LeCoultre", "Master Control"),
        ("Breguet", "Classique"), ("Zenith", "El Primero"), ("Heuer", "Carrera"),
        ("Universal Geneve", "Compax"), ("Longines", "Heritage"), ("A. Lange & Sohne", "Lange 1"),
    ],
    "6 affordable watches with real soul": [
        ("Seiko", "5 Sports"), ("Casio", "F-91W"), ("Hamilton", "Khaki Field"), ("Timex", "Marlin"),
        ("Orient", "Bambino"), ("Citizen", "Promaster"), ("Swatch", "MoonSwatch"), ("Tissot", "PRX"),
    ],
}

SESSION = requests.Session()
SESSION.headers.update({
"User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/129.0.0.0 Safari/537.36"
),
"Referer": "https://www.hodinkee.com/",
})
@@ -132,10 +148,13 @@
log = logging.getLogger("chrono")


def run(cmd, timeout=240, check=True, input_text=None):
# ============================================================
# GENERAL UTILITIES
# ============================================================

def run(cmd, timeout=240, check=True):
result = subprocess.run(
[str(x) for x in cmd],
        input=input_text,
stdout=subprocess.PIPE,
stderr=subprocess.PIPE,
text=True,
@@ -155,13 +174,6 @@ def clean_text(value):
return re.sub(r"\s+", " ", value).strip()


def _canon_url(url):
    if not url:
        return ""
    p = urlparse(url.strip())
    return f"{p.scheme.lower()}://{p.netloc.lower()}{p.path}"


def is_photo_url(url):
if not url:
return False
@@ -172,159 +184,225 @@ def is_photo_url(url):


def prep_spoken_text(text):
    """Shape punctuation and phrasing so TTS sounds natural and conversational."""
    t = clean_text(text)
    t = t.replace(" — ", ", ")
    t = re.sub(r"\s+([,.!?])", r"\1", t)
    return t.strip()
    text = clean_text(text)
    text = text.replace(" — ", ", ")
    text = re.sub(r"\s+([,.!?])", r"\1", text)
    return text.strip()


def limit_scene(text, max_words=26):
    """Keep each scene short so the whole Reel lands around 30-40 seconds."""
    words = text.split()
def limit_scene(text, max_words=25):
    words = prep_spoken_text(text).split()
if len(words) <= max_words:
        return text
        return " ".join(words)
cut = " ".join(words[:max_words])
m = re.match(r"^(.*[.!?])\s", cut + " ")
if m and len(m.group(1).split()) >= 8:
return m.group(1)
return cut.rstrip(",;:-") + "."


def _font(path, size):
    if Path(path).exists():
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            pass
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


def _fit(draw, text, path, maxw, start, floor=14):
    s = start
    while s > floor and draw.textlength(text, font=_font(path, s)) > maxw:
        s -= 2
    return _font(path, s)
def gemini_json(prompt, temperature=0.35, timeout=45, images=None):
    """Gemini JSON helper. Optional images are PIL images."""
    if not GEMINI_KEY:
        return None

    parts = [{"text": prompt}]

def watch_subject_key(title="", url=""):
    """Normalize a story title/URL into a watch key so repeat stories on the same watch are caught."""
    raw = clean_text(title).lower()
    raw = re.sub(
        r"\b(hands-on|hands on|review|introducing|first look|live pics|with|for|the|and|in|of|at|on|hodinkee)\b",
        " ",
        raw,
    )
    tokens = re.findall(r"[a-z0-9]+", raw)
    if tokens:
        return " ".join(tokens[:5])
    path_tokens = [t for t in re.findall(r"[a-z0-9]+", urlparse(url or "").path.lower()) if not t.isdigit()]
    return " ".join(path_tokens[-4:])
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
    RELATED_CONTAINERS = {
        "related", "recommended", "trending", "sidebar", "more-from", "promo", "newsletter"
    RELATED = {
        "related", "recommended", "trending", "sidebar", "more-from",
        "promo", "newsletter", "most-popular",
}

def __init__(self, base_url):
super().__init__(convert_charrefs=True)
self.base_url = base_url
self.skip_depth = 0
self.related_depth = 0
        self.in_p = False
        self.in_h1 = False
        self.paragraph = []
        self.heading = []
self.paragraphs = []
self.images = []
self.seen_images = set()
self.links = []
self.title = ""
        self.in_p = False
        self.in_h1 = False
        self.paragraph = []
        self.heading = []

    def _is_related_attrs(self, attrs):
    def related_attrs(self, attrs):
blob = " ".join([
str(attrs.get("class") or ""),
str(attrs.get("id") or ""),
str(attrs.get("data-testid") or ""),
str(attrs.get("aria-label") or ""),
]).lower()
        return any(tok in blob for tok in self.RELATED_CONTAINERS)
        return any(t in blob for t in self.RELATED)

    def add_image(self, raw_url, context="", is_hero=False):
    def add_image(self, raw_url, context="", hero=False):
if not raw_url or self.related_depth:
return
raw_url = raw_url.strip()
if raw_url.startswith(("data:", "blob:")):
return
        full = urljoin(self.base_url, raw_url)
        parsed = urlparse(full)
        if parsed.scheme not in ("http", "https") or not is_photo_url(full):
        url = urljoin(self.base_url, raw_url)
        if urlparse(url).scheme not in ("http", "https") or not is_photo_url(url):
return
        low = full.lower()
        if any(term in low for term in BAD_IMAGE_TERMS):
        if any(term in url.lower() for term in BAD_IMAGE_TERMS):
return
        canon = _canon_url(full)
        if canon and canon not in self.seen_images:
            self.seen_images.add(canon)
        if url not in self.seen_images:
            self.seen_images.add(url)
self.images.append({
                "url": full,
                "meta": clean_text(context + " " + full).lower(),
                "is_hero": is_hero,
                "url": url,
                "meta": clean_text(context + " " + url).lower(),
                "is_hero": hero,
})

    def handle_starttag(self, tag, attrs):
    def handle_starttag(self, tag, raw_attrs):
tag = tag.lower()
        attrs = dict(attrs)
        attrs = dict(raw_attrs)

if tag in self.SKIP:
self.skip_depth += 1
return
if self.skip_depth:
return
        if self._is_related_attrs(attrs):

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
                self.add_image(attrs.get("content"), attrs.get("alt", ""), is_hero=True)
                self.add_image(
                    attrs.get("content"),
                    attrs.get("alt", ""),
                    hero=True,
                )
if prop in ("og:title", "twitter:title") and not self.title:
self.title = clean_text(attrs.get("content"))
        elif tag == "img":
            if self.related_depth:
                return
            recent_p = self.paragraphs[-1][-180:] if self.paragraphs else ""

        elif tag == "img" and not self.related_depth:
            recent = self.paragraphs[-1][-250:] if self.paragraphs else ""
context = " ".join([
attrs.get("alt", ""),
attrs.get("title", ""),
attrs.get("class", ""),
                recent_p,
                recent,
])
            chosen_url = ""

            chosen = ""
for key in ("src", "data-src", "data-lazy-src", "data-original"):
if attrs.get(key):
                    chosen_url = attrs[key]
                    chosen = attrs[key]
break

srcset = attrs.get("srcset") or attrs.get("data-srcset")
if srcset:
                candidates = []
                choices = []
for item in srcset.split(","):
bits = item.strip().split()
if bits:
                        candidates.append(bits[0])
                if candidates:
                    chosen_url = candidates[-1]
            if chosen_url:
                is_hero = "hero" in chosen_url.lower() or "hero" in context.lower()
                self.add_image(chosen_url, context, is_hero=is_hero)
                        choices.append(bits[0])
                if choices:
                    chosen = choices[-1]

            if chosen:
                self.add_image(chosen, context, hero=("hero" in context.lower()))

elif tag == "a":
href = attrs.get("href", "").strip()
if href:
@@ -338,21 +416,25 @@ def handle_starttag(self, tag, attrs):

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
            paragraph = clean_text("".join(self.paragraph))
            if len(paragraph) >= 35:
                self.paragraphs.append(paragraph)
            p = clean_text("".join(self.paragraph))
            if len(p) >= 35:
                self.paragraphs.append(p)

def handle_data(self, data):
if self.skip_depth or self.related_depth:
@@ -363,51 +445,21 @@ def handle_data(self, data):
self.paragraph.append(data)


def load_used_entries():
def load_used():
try:
data = json.loads(USED_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            urls = set()
            keys = set()
            entries = []
            for item in data:
                if isinstance(item, str):
                    urls.add(item)
                    entries.append({"url": item, "key": ""})
                elif isinstance(item, dict):
                    u = str(item.get("url") or "").strip()
                    k = str(item.get("key") or "").strip()
                    if u:
                        urls.add(u)
                    if k:
                        keys.add(k)
                    entries.append({"url": u, "key": k})
            return urls, keys, entries
        return set(data) if isinstance(data, list) else set()
except Exception:
        pass
    return set(), set(), []
        return set()


def save_used(url, title=""):
    if not url and not title:
def save_used(url):
    if not url:
return
REELS.mkdir(parents=True, exist_ok=True)
    _, _, entries = load_used_entries()
    key = watch_subject_key(title=title, url=url)
    entries.append({"url": url or "", "key": key})
    USED_FILE.write_text(
        json.dumps(entries[-400:], indent=2),
        encoding="utf-8",
    )


def _already_used_article(url="", title="", used_urls=None, used_keys=None):
    used_urls = used_urls or set()
    used_keys = used_keys or set()
    if url and url in used_urls:
        return True
    wkey = watch_subject_key(title=title, url=url)
    return bool(wkey and wkey in used_keys)
    used = load_used()
    used.add(url)
    USED_FILE.write_text(json.dumps(sorted(used)[-300:], indent=2), encoding="utf-8")


def fetch_candidates():
@@ -416,471 +468,560 @@ def fetch_candidates():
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
                        "title": title or "Watch industry story",
                        "title": title or "Watch story",
"url": link,
                        "summary": desc[:1200],
                        "summary": desc[:2000],
})

if candidates:
break

except Exception as exc:
            log.warning("RSS fetch failed for %s: %s", feed, exc)
            log.warning("RSS error: %s", exc)

try:
        response = SESSION.get("https://www.hodinkee.com/latest", timeout=20)
        response = SESSION.get("https://www.hodinkee.com/latest", timeout=25)
response.raise_for_status()
parser = ArticleParser(response.url)
parser.feed(response.text)
        for link in parser.links[:35]:

        for link in parser.links[:50]:
if link not in seen:
seen.add(link)
candidates.append({
                    "title": "Hodinkee watch story",
                    "url": link,
                    "summary": "",
                })
                    "title": "Hodinkee watch article",
                "url": link,
                "summary": "",
            })

except Exception as exc:
        log.warning("Latest-page discovery failed: %s", exc)
        log.warning("Latest discovery error: %s", exc)

    return candidates[:50]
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
        response = SESSION.get(url, timeout=25)
        response = SESSION.get(url, timeout=30)
response.raise_for_status()

parser = ArticleParser(response.url)
parser.feed(response.text)
        body = " ".join(parser.paragraphs)[:8000]
        title = parser.title or candidate.get("title") or "Watchmaking story"
        if len(body) < MIN_ARTICLE_CHARS:
            body = candidate.get("summary") or body or title

        body = "\n\n".join(parser.paragraphs)
        body = body[:MAX_ARTICLE_TEXT]

return {
            "title": title,
            "title": parser.title or candidate.get("title") or "Watch story",
"url": response.url,
            "text": body,
            "images": parser.images[:35],
            "text": body or candidate.get("summary") or "",
            "images": parser.images[:60],
}

except Exception as exc:
        log.warning("Article scrape failed: %s", exc)
        log.warning("Article scrape failed (%s): %s", url, exc)
return {
            "title": candidate.get("title") or "Watchmaking story",
            "title": candidate.get("title") or "Watch story",
"url": url,
            "text": candidate.get("summary") or candidate.get("title") or "",
            "text": candidate.get("summary") or "",
"images": [],
}


def _article_quality_score(article, topic_query=""):
    title = (article.get("title") or "").lower()
    text = (article.get("text") or "").strip()
    imgs = article.get("images") or []
    q = (topic_query or "").strip().lower()
# ============================================================
# ARTICLE-FIRST AI RESEARCH
# ============================================================

    score = 0
    if len(text) >= MIN_ARTICLE_CHARS:
        score += 25
    else:
        score -= 30
def analyze_entire_article(article):
    """Gemini reads the article before any scene images are searched."""

    if len(imgs) >= 4:
        score += 25
    elif len(imgs) >= 2:
        score += 12
    else:
        score -= 20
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

    if any(t in title for t in SKIP_STORY_TERMS):
        score -= 80
    if q and q not in "roundup auction":
        if any(t in title for t in ROUNDUP_TERMS) and q not in title:
            score -= 25
    elif any(t in title for t in ROUNDUP_TERMS):
        score -= 15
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

    return score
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

def choose_article(candidates, picked_urls, topic_query=""):
    used_urls, used_keys, _ = load_used_entries()
    q = (topic_query or "").strip()
    return research

    if q:
        if q.startswith("http://") or q.startswith("https://"):
            return scrape_article({"title": "Selected Hodinkee Story", "url": q, "summary": ""})

        q_low = q.lower()
        terms = [t for t in re.findall(r"[a-z0-9]{2,}", q_low)]

        def match_score(c):
            blob = f"{c.get('title', '')} {c.get('summary', '')} {c.get('url', '')}".lower()
            s = 0
            if q_low in blob:
                s += 50
            for t in terms:
                if t in blob:
                    s += 10
            if c.get("url") in picked_urls:
                s -= 1000
            elif _already_used_article(c.get("url", ""), c.get("title", ""), used_urls, used_keys):
                s -= 30
            return s

        ranked = sorted(candidates, key=match_score, reverse=True)
        for c in ranked:
            if c.get("url") not in picked_urls and match_score(c) > 0:
                log.info("Matched topic '%s' -> %s", q, c.get("url"))
                return scrape_article(c)

        for c in ranked:
            if c.get("url") not in picked_urls:
                log.info("No exact match for '%s'; using best candidate %s", q, c.get("url"))
                return scrape_article(c)

    filtered = [
        c for c in candidates
        if not any(t in f"{c.get('title', '')} {c.get('url', '')}".lower() for t in SKIP_STORY_TERMS)
    ] or candidates

    fresh = [
        c for c in filtered
        if c.get("url") not in picked_urls
        and not _already_used_article(c.get("url", ""), c.get("title", ""), used_urls, used_keys)
    ]
    unpicked = [c for c in filtered if c.get("url") not in picked_urls]
    pool = fresh or unpicked or filtered
    if not pool:
        raise RuntimeError("No Hodinkee articles were discovered.")

    pool = sorted(
        pool,
        key=lambda c: (
            not any(rt in f"{c.get('title', '')} {c.get('url', '')}".lower() for rt in ROUNDUP_TERMS),
            bool(c.get("summary")),
            len(c.get("summary", "")),
        ),
        reverse=True,
def generate_script(article, research, topic_query=""):
    if not GEMINI_KEY:
        return fallback_script(article)

    focus = (
        f"Additional user topic: {topic_query}\n"
        if topic_query else ""
)
    shortlist = pool[:8]
    random.shuffle(shortlist)

    best_article = None
    best_score = -10**9
    for cand in shortlist:
        art = scrape_article(cand)
        is_rep = _already_used_article(art.get("url", ""), art.get("title", ""), used_urls, used_keys)
        if fresh and is_rep:
            log.info("Skipping scraped repeat watch story: %r", art.get("title"))
            continue
        sc = _article_quality_score(art, topic_query=q) - (50 if is_rep else 0)
        log.info(
            "Article check: %r -> score=%d, images=%d, chars=%d",
            art.get("title"), sc, len(art.get("images") or []), len(art.get("text") or ""),
        )
        if sc >= 35 and not is_rep:
            return art
        if sc > best_score:
            best_score = sc
            best_article = art

    return best_article or scrape_article(shortlist[0])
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

def fallback_script(article, topic_query=""):
    title = article["title"]
    excerpt = clean_text(article["text"])[:650]
    if not excerpt:
        excerpt = title
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", excerpt) if len(s.strip()) > 20]
scenes = []
    for idx in range(5):
        line = sentences[idx] if idx < len(sentences) else excerpt[:180]
    for i in range(5):
        line = sentences[i] if i < len(sentences) else article["title"]
        line = limit_scene(line)
scenes.append({
            "voice": limit_scene(prep_spoken_text(line)),
            "view": "detail" if idx % 2 else "front",
            "photo_hint": title,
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
        "title": title[:85],
        "caption": f"{title[:130]} #watches #horology #watchcollecting",
        "title": article["title"][:80],
        "caption": article["title"] + " #watches #horology #watchcollecting",
"scenes": scenes,
}


def gemini_json(prompt, temperature=0.9):
    if not GEMINI_KEY:
        return None
    for model in MODELS:
        try:
            r = SESSION.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": GEMINI_KEY},
                json={
                    "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                    "generationConfig": {
                        "responseMimeType": "application/json",
                        "temperature": temperature,
                    },
                },
                timeout=35,
            )
            if r.status_code in (404, 429, 500, 502, 503, 504):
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
            r.raise_for_status()
            parts = r.json()["candidates"][0]["content"]["parts"]
            raw = re.sub(
                r"^```(?:json)?\s*|\s*```$",
                "",
                "".join(p.get("text", "") for p in parts).strip(),
                flags=re.I,
            )
            return json.loads(raw[raw.find("{"): raw.rfind("}") + 1])
        except Exception as exc:
            log.warning("gemini_json failed (%s): %s", model, exc)
    return None

            metadata = " ".join([
                str(item.get("title", "")),
                str(item.get("alt", "")),
                str(item.get("source", "")),
                str(item.get("url", "")),
                query,
            ])

def generate_script(article, topic_query="", batch_idx=0):
    if not GEMINI_KEY:
        log.warning("GEMINI_KEY missing; using grounded fallback script.")
        return fallback_script(article, topic_query=topic_query)
            results.append({
                "url": image_url,
                "meta": clean_text(metadata).lower(),
                "is_hero": False,
                "source": item.get("url", ""),
            })

    image_context = [
        clean_text(image.get("meta", ""))[:140]
        for image in article.get("images", [])[:10]
    ]
    focus_instruction = (
        f"USER TOPIC FOCUS: Emphasize '{topic_query}' where covered in the article.\n"
        if topic_query else ""
    )
            if len(results) >= limit:
                break

    prompt = f"""Rewrite the core story and concrete details from this watch article into a tight, natural 5-part spoken Reel script.
Stick closely to what the article actually says: names, references, numbers, auction/release details, and specific observations, rephrased into direct, conversational speech.
{focus_instruction}
GUIDELINES:
- Scene 1 is a hook of 14 words or fewer: one surprising, specific fact from the article, said like you're telling a friend. No greeting, no "did you know", never start with the brand name alone.
- Every scene is 14-24 words. Whole script 80-105 words. Shorter is better.
- Use contractions and short sentences. Vary rhythm. Say numbers the way people speak them.
- Scene 5 lands on a real opinion or one concrete detail worth remembering, not a summary.
- Stay faithful to the article; never invent facts or specs.
- Ban: "timeless", "game changer", "testament to", "in the world of watches", "iconic", "elevate", "journey".
- view must be one of: front, back, detail, wrist, people, workshop.
- photo_hint: 3-6 words naming the exact watch part or moment the picture should show.
- Caption: one punchy line + Hodinkee nod + 3-4 hashtags.
- Return ONLY valid JSON:
{{"title":"...", "caption":"...", "scenes":[{{"voice":"...", "view":"front", "photo_hint":"..."}}]}}

ARTICLE TITLE: {article['title']}
ARTICLE URL: {article['url']}
ARTICLE IMAGE CAPTIONS: {json.dumps(image_context)}
ARTICLE TEXT:
{article['text'][:6500]}"""
    except Exception as exc:
        log.warning("Image search failed for '%s': %s", query, exc)

    for model in MODELS:
        for attempt in range(2):
            try:
                response = SESSION.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": GEMINI_KEY},
                    json={
                        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                        "generationConfig": {
                            "responseMimeType": "application/json",
                            "temperature": 0.9,
                        },
                    },
                    timeout=35,
                )
                if response.status_code in (429, 500, 502, 503, 504):
                    time.sleep(2 * (attempt + 1))
                    continue
                if response.status_code == 404:
                    break
                response.raise_for_status()
                parts = response.json().get("candidates", [{}])[0].get(
                    "content", {}
                ).get("parts", [])
                raw = "".join(p.get("text", "") for p in parts).strip()
                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
                start, end = raw.find("{"), raw.rfind("}")
                data = json.loads(raw[start:end + 1])
                scenes = data.get("scenes") or []
                if len(scenes) != 5:
                    raise ValueError("Gemini did not return exactly five scenes.")
                for scene in scenes:
                    scene["voice"] = limit_scene(prep_spoken_text(scene.get("voice")))
                    scene["photo_hint"] = clean_text(scene.get("photo_hint"))
                    view = str(scene.get("view", "detail")).lower()
                    scene["view"] = view if view in {
                        "front", "back", "detail", "wrist", "people", "workshop"
                    } else "detail"
                    if len(scene["voice"]) < 12:
                        raise ValueError("A scene has insufficient narration.")
                data["scenes"] = scenes
                data["title"] = clean_text(data.get("title")) or article["title"]
                data["caption"] = clean_text(data.get("caption")) or article["title"]
                return data
            except Exception as exc:
                log.warning("Script generation failed (%s): %s", model, exc)
                time.sleep(1.5)
    return results

    log.warning("All Gemini attempts failed; using fallback script.")
    return fallback_script(article, topic_query=topic_query)

def build_scene_queries(article, research, scene):
    """Multiple targeted searches rather than one broad search."""
    exact = " ".join([
        clean_text(research.get("brand", "")),
        clean_text(research.get("model", "")),
        clean_text(research.get("reference", "")),
    ]).strip()

def image_score(item, hint, title, view):
    meta = item.get("meta", "").lower()
    url = item.get("url", "").lower()
    stop = {
        "the", "and", "for", "with", "from", "watch", "watches",
        "hodinkee", "look", "this", "that", "photo", "story", "news",
    }
    title_tokens = set(re.findall(r"[a-z0-9]{3,}", title.lower())) - stop
    hint_tokens = set(re.findall(r"[a-z0-9]{3,}", hint.lower())) - stop
    meta_tokens = set(re.findall(r"[a-z0-9]{3,}", meta))
    hint = clean_text(scene.get("photo_hint", ""))
    requested = clean_text(scene.get("image_search", ""))
    view = clean_text(scene.get("view", "detail"))
    title = clean_text(article.get("title", ""))

    score = 0
    if item.get("is_hero") or "hero" in url:
        score += 12
    score += 8 * len(title_tokens & meta_tokens)
    score += 5 * len(hint_tokens & meta_tokens)

    view_terms = {
        "front": {"dial", "face", "front", "hands"},
        "back": {"back", "caseback", "movement", "calibre", "caliber", "rotor", "hinged"},
        "detail": {"detail", "crown", "bezel", "dial", "hands", "finishing", "hinged", "caseback"},
        "wrist": {"wrist", "wearing", "on-wrist"},
        "people": {"watchmaker", "founder", "collector", "portrait", "interview"},
        "workshop": {"workshop", "bench", "maker", "tools", "assembly"},
    }
    score += 3 * len(view_terms.get(view, set()) & meta_tokens)
    queries = []

    if any(term in meta for term in BAD_IMAGE_TERMS):
        score -= 100
    return score
    if requested:
        queries.append(requested)

    if exact:
        queries.append(f"{exact} {hint} {view} photograph".strip())
        queries.append(f"{exact} {view} high resolution")
    else:
        queries.append(f"{title} {hint} {view} photograph")

def verify_image_with_gemini(img_path, article_title, voice_text, photo_hint, strict_hint=True):
    """Return True if the image matches the article subject (and specific scene/feature when strict_hint=True)."""
    if not GEMINI_KEY:
        return True
    for extra in research.get("search_terms", [])[:4]:
        if extra:
            queries.append(f"{exact or title} {clean_text(extra)} {hint}")

    try:
        with Image.open(img_path) as im:
            preview = im.copy()
            preview.thumbnail((768, 768), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            preview.convert("RGB").save(buf, format="JPEG", quality=80)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        detail_focus = any(
            k in f"{photo_hint} {voice_text}".lower()
            for k in (
                "case back", "caseback", "hinged", "movement", "calibre",
                "caliber", "rotor", "engraving", "clasp", "crown", "lug",
            )
        )
    # Preserve order and deduplicate.
    unique = []
    seen = set()
    for q in queries:
        q = re.sub(r"\s+", " ", q).strip()
        if q and q.lower() not in seen:
            seen.add(q.lower())
            unique.append(q)

    return unique[:5]


def search_scene_images(article, research, scene):
    """Combine article images with targeted independent web searches."""
    candidates = []
    seen = set()

    # Article images get first inclusion, but are not automatically preferred.
    for item in article.get("images", []):
        url = item.get("url", "")
        if url and url not in seen:
            seen.add(url)
            candidates.append({
                "url": url,
                "meta": clean_text(item.get("meta", "")).lower(),
                "is_hero": bool(item.get("is_hero")),
                "source": article.get("url", ""),
            })

        if strict_hint and detail_focus:
            requirement = (
                f"Does this image show the ACTUAL watch/subject of the article AND clearly show or depict "
                f"the specific feature/angle mentioned in '{photo_hint}' / narration (such as a hinged case back, "
                "caseback, movement, or specific detail) rather than just a generic front dial view or unrelated watch?"
            )
        elif strict_hint:
            requirement = (
                "Does this image show the ACTUAL watch/subject of the article AND reasonably fit "
                f"the scene/hint ('{photo_hint}') without showing an unrelated watch brand/model or cutting off the main subject?"
            )
        else:
            requirement = (
                "Does this image show the ACTUAL watch/subject of the article (even from a different "
                "angle/view than the narration) rather than an unrelated watch brand/model or random photo?"
            )
    queries = build_scene_queries(article, research, scene)

        prompt = (
            "You are verifying visual correspondence for a watch Reel.\n"
            f"Article title: {article_title}\n"
            f"Scene narration: {voice_text}\n"
            f"Scene visual hint: {photo_hint}\n\n"
            f"{requirement}\n"
            'Reply with JSON only: {"match": true/false, "reason": "short phrase"}'
        )
    for query in queries:
        log.info("IMAGE SEARCH: %s", query)
        found = ddg_image_search(query, limit=15)
        for item in found:
            url = item.get("url", "")
            if url and url not in seen:
                seen.add(url)
                candidates.append(item)

        for model in ["gemini-flash-lite-latest", "gemini-2.5-flash"]:
            try:
                r = SESSION.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": GEMINI_KEY},
                    json={
                        "contents": [{
                            "role": "user",
                            "parts": [
                                {"text": prompt},
                                {"inline_data": {"mime_type": "image/jpeg", "data": b64}},
                            ],
                        }],
                        "generationConfig": {
                            "responseMimeType": "application/json",
                            "temperature": 0.1,
                        },
                    },
                    timeout=20,
                )
                if r.status_code in (429, 500, 502, 503, 504):
                    continue
                if r.status_code == 404:
                    break
                r.raise_for_status()
                parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                raw = "".join(p.get("text", "") for p in parts).strip()
                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
                start, end = raw.find("{"), raw.rfind("}")
                if start != -1 and end != -1:
                    verdict = json.loads(raw[start:end + 1])
                    matched = bool(verdict.get("match"))
                    log.info(
                        "Vision check (%s, strict=%s): %s (%s)",
                        model, strict_hint, matched, verdict.get("reason", ""),
                    )
                    return matched
            except Exception as exc:
                log.warning("Vision check skipped (%s): %s", model, exc)
                continue
    except Exception as exc:
        log.warning("Vision check prep failed: %s", exc)
        if len(candidates) >= MAX_IMAGES_PER_SCENE:
            break

    return True
    log.info("Scene search found %d candidates", len(candidates))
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
    width, height = image.size
    if width < 360 or height < 260:
    w, h = image.size
    if w < 360 or h < 260:
return False
    if width > height * 2.3 and height < 500:
    if w > h * 2.3 and h < 500:
return False
return True


def is_mostly_white_cutout(image):
small = image.resize((64, 64), Image.Resampling.BILINEAR)
    get_flat = getattr(small, "get_flattened_data", None)
    pixels = list(get_flat() if callable(get_flat) else small.getdata())
    pixels = list(small.getdata())
bright = sum(1 for r, g, b in pixels if r > 242 and g > 242 and b > 242)
    return (bright / max(1, len(pixels))) > 0.52
    return bright / max(1, len(pixels)) > 0.52


def load_image_bytes(raw):
    with Image.open(io.BytesIO(raw)) as image:
        image.load()
        return ImageOps.exif_transpose(image.copy())


def make_backdrop(path, seed=0):
@@ -892,234 +1033,330 @@ def make_backdrop(path, seed=0):
image.save(path, "JPEG", quality=94)


VARIANT_ANCHORS = [(0.5, 0.46), (0.44, 0.45), (0.56, 0.47), (0.5, 0.38), (0.5, 0.54)]


def compose_photo(source, output, variant=0):
    """Full-bleed editorial frame with subject-safe centering so watches/details stay in frame."""
    """Full-screen cinematic crop and editorial background."""
source = ImageOps.exif_transpose(source).convert("RGB")

if is_mostly_white_cutout(source):
        mx = int(source.width * 0.06)
        my = int(source.height * 0.06)
        mx = int(source.width * 0.07)
        my = int(source.height * 0.07)
if source.width - 2 * mx > 240 and source.height - 2 * my > 240:
source = source.crop((mx, my, source.width - mx, source.height - my))

    if variant:
        ax, ay = VARIANT_ANCHORS[variant % len(VARIANT_ANCHORS)]
        cw, ch = int(source.width * 0.78), int(source.height * 0.78)
        if cw >= 480 and ch >= 340:
            x0 = max(0, min(source.width - cw, int((source.width - cw) * ax)))
            y0 = max(0, min(source.height - ch, int((source.height - ch) * ay)))
            source = source.crop((x0, y0, x0 + cw, y0 + ch))

aspect = source.width / max(1, source.height)

    if aspect <= 0.8:
    if aspect <= 0.80:
canvas = ImageOps.fit(
            source, (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS, centering=(0.5, 0.44)
            source, (WIDTH, HEIGHT),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.4),
)
else:
        bg = ImageOps.fit(source, (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS, centering=(0.5, 0.45))
        bg = ImageOps.fit(source, (WIDTH, HEIGHT), Image.Resampling.LANCZOS)
bg = bg.filter(ImageFilter.GaussianBlur(40))
bg = Image.blend(bg, Image.new("RGB", (WIDTH, HEIGHT), (8, 10, 14)), 0.70)
        fh = int(round(min(1420, max(980, WIDTH / aspect))))
        fg = ImageOps.fit(source, (WIDTH, fh), method=Image.Resampling.LANCZOS, centering=(0.5, 0.45))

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
        y = max(160, min((HEIGHT - fh) // 2 - 110, HEIGHT - fh - 430))
        y = max(120, min((HEIGHT - fh) // 2 - 120, HEIGHT - fh - 420))
canvas.paste(fg, (0, y), mask)

    # Caption shadow.
gh = 820
grad = Image.new("L", (WIDTH, gh))
gd = ImageDraw.Draw(grad)
for yy in range(gh):
gd.line([(0, yy), (WIDTH, yy)], fill=int(205 * (yy / gh) ** 1.6))
    canvas.paste(Image.new("RGB", (WIDTH, gh), (6, 8, 12)), (0, HEIGHT - gh), grad)
    canvas.paste(
        Image.new("RGB", (WIDTH, gh), (6, 8, 12)),
        (0, HEIGHT - gh), grad,
    )

th = 340
    tgrad = Image.new("L", (WIDTH, th))
    td = ImageDraw.Draw(tgrad)
    top_grad = Image.new("L", (WIDTH, th))
    td = ImageDraw.Draw(top_grad)
for yy in range(th):
td.line([(0, yy), (WIDTH, yy)], fill=int(150 * (1 - yy / th) ** 1.5))
    canvas.paste(Image.new("RGB", (WIDTH, th), (6, 8, 12)), (0, 0), tgrad)
    canvas.paste(
        Image.new("RGB", (WIDTH, th), (6, 8, 12)),
        (0, 0), top_grad,
    )

canvas.save(output, "JPEG", quality=95)


def _open_bytes(raw):
    with Image.open(io.BytesIO(raw)) as image:
        image.load()
        return image.copy()
def judge_image_with_gemini(image_path, article, research, scene):
    """Gemini evaluates the actual downloaded image against the full story."""
    if not GEMINI_KEY:
        return {"score": 50, "reason": "No Gemini key; image verification disabled."}

    try:
        image = load_image_bytes(Path(image_path).read_bytes())
        image.thumbnail((900, 900), Image.Resampling.LANCZOS)

        prompt = f"""
You are a STRICT image editor for THE CHRONO ARCHIVE.

def fetch_watch_fallback_images(title, hint, view):
    """Search Wikimedia Commons and Openverse for extra photos of the specific watch/detail."""
    base = re.sub(r"[^a-zA-Z0-9\s-]", " ", title or "").strip()
    words = [
        w for w in base.split()
        if w.lower() not in {"hands", "on", "review", "introducing", "with", "from", "the", "and", "for", "hodinkee", "live", "pics"}
    ]
    core = " ".join(words[:5]).strip()
    queries = []
    if core and hint:
        queries.append(f"{core} {hint}")
    if hint and any(k in hint.lower() for k in ("caseback", "case back", "hinged", "movement", "calibre")):
        queries.append(f"{core} caseback" if core else f"{hint} watch")
    if core:
        queries.append(f"{core} watch")
    if hint:
        queries.append(f"{hint} watch")

    deduped_q = []
    for q in queries:
        qn = re.sub(r"\s+", " ", q).strip()
        if qn and qn.lower() not in {x.lower() for x in deduped_q}:
            deduped_q.append(qn)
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
):
    """
    Scene image selection:
    - Analyze complete article first (done before this function).
    - Search article images and web images.
    - Download many candidates.
    - Ask Gemini to score every image.
    - Pick highest-scoring relevant image.
    """

    candidates = search_scene_images(article, research, scene)
    candidates.sort(
        key=lambda item: metadata_score(item, article, research, scene),
        reverse=True,
    )

    best = None
    best_score = -1
    best_reason = ""

    # Up to 25 candidate images get downloaded and judged per scene.
    max_judged = min(25, len(candidates))

    for idx, item in enumerate(candidates[:max_judged], 1):
        url = item.get("url", "")
        if not url or not is_photo_url(url):
            continue

        if verified_cache.get(url, {}).get("score", 0) < 0:
            continue

    found, seen = [], set()
    for q in deduped_q[:3]:
try:
            r = SESSION.get(
                "https://commons.wikimedia.org/w/api.php",
                params={
                    "action": "query", "generator": "search", "format": "json",
                    "gsrsearch": q, "gsrnamespace": 6, "gsrlimit": 8,
                    "prop": "imageinfo", "iiprop": "url|size|mime", "iiurlwidth": 1000,
                },
                headers={"Referer": "https://commons.wikimedia.org/"},
                timeout=20,
            response = SESSION.get(url, timeout=25)
            if not response.ok or len(response.content) < 12000:
                continue

            raw = response.content
            src = load_image_bytes(raw)
            if not is_usable_photo(src):
                continue

            # Save a candidate preview to be judged by Gemini.
            candidate_path = output.with_name(f"candidate_{seed}_{idx}.jpg")
            src.convert("RGB").save(candidate_path, "JPEG", quality=92)

            verdict = judge_image_with_gemini(
                candidate_path, article, research, scene
)
            if r.ok:
                for p in (r.json().get("query") or {}).get("pages", {}).values():
                    ii = (p.get("imageinfo") or [{}])[0]
                    url = ii.get("thumburl") or ii.get("url") or ""
                    ck = _canon_url(url)
                    if (
                        url and ck and ck not in seen and is_photo_url(url)
                        and ii.get("mime") in ("image/jpeg", "image/png")
                        and (ii.get("width") or 0) >= 360 and (ii.get("height") or 0) >= 260
                    ):
                        seen.add(ck)
                        found.append({"url": url, "meta": f"{q} {p.get('title', '')}".lower(), "is_hero": False})
        except Exception as exc:
            log.warning("Commons watch search failed (%s): %s", q, exc)
            candidate_path.unlink(missing_ok=True)

        try:
            r = SESSION.get(
                "https://api.openverse.org/v1/images/",
                params={"q": q, "page_size": "6"},
                timeout=20,
            score = int(verdict.get("score", 0))
            reason = verdict.get("reason", "")

            verified_cache[url] = {
                "score": score,
                "reason": reason,
            }

            log.info(
                "CANDIDATE %d/%d: score=%d %s",
                idx, max_judged, score, reason,
)
            if r.ok:
                for item in r.json().get("results") or []:
                    url = item.get("url") or ""
                    ck = _canon_url(url)
                    if (
                        url and ck and ck not in seen and is_photo_url(url)
                        and (item.get("width") or 0) >= 360 and (item.get("height") or 0) >= 260
                    ):
                        seen.add(ck)
                        found.append({"url": url, "meta": f"{q} {item.get('title', '')}".lower(), "is_hero": False})
        except Exception as exc:
            log.warning("Openverse watch search failed (%s): %s", q, exc)

    return found[:12]
            if url in used_urls:
                score -= 8

            if score > best_score:
                best_score = score
                best = (url, raw)
                best_reason = reason

            # A nearly perfect candidate is enough.
            if best_score >= 96:
                break

        except Exception as exc:
            log.warning("Candidate download/judge failed: %s", exc)
            continue

    if best and best_score >= VISION_MIN_SCORE:
        url, raw = best
        src = load_image_bytes(raw)
        compose_photo(src, output, variant=seed % 5)
        used_urls.add(url)
        log.info(
            "SELECTED IMAGE score=%d (%s)",
            best_score, best_reason,
        )
        return url

def download_scene_image(images, hint, title, view, voice_text, output, used_urls,
                         verified_cache, seed, use_counts=None):
    """Pick a vision-verified image with canonical URL deduplication and detail-aware fallback."""
    if use_counts is None:
        use_counts = {}
    log.warning(
        "No candidate passed visual verification (best=%d). Searching fallback article images.",
        best_score,
    )

    ranked = sorted(
        images,
        key=lambda item: (
            _canon_url(item.get("url", "")) not in used_urls,
            -use_counts.get(_canon_url(item.get("url", "")), 0),
            image_score(item, hint, title, view),
        ),
    # Relaxed fallback: still must be judged as the correct subject.
    article_candidates = article.get("images", [])
    article_candidates.sort(
        key=lambda item: metadata_score(item, article, research, scene),
reverse=True,
)
    pool = []

    def _scan(candidates, limit, allow_reuse_strict=False):
        for item in candidates[:limit]:
            url = item.get("url", "")
            ck = _canon_url(url)
            if not url or not ck or not is_photo_url(url):
                continue
            if verified_cache.get(ck) is False:
                continue
            if not allow_reuse_strict and ck in used_urls:
    for item in article_candidates[:12]:
        url = item.get("url", "")
        if not url or not is_photo_url(url):
            continue

        try:
            response = SESSION.get(url, timeout=20)
            if not response.ok or len(response.content) < 12000:
continue
            try:
                response = SESSION.get(url, timeout=25)
                if not response.ok or len(response.content) < 12000:
                    continue
                raw = response.content
                src = _open_bytes(raw)
                if not is_usable_photo(src):
                    continue

                shot_idx = use_counts.get(ck, 0)
                compose_photo(src, output, variant=shot_idx)

                if verify_image_with_gemini(output, title, voice_text, hint, strict_hint=True):
                    verified_cache[ck] = True
                    used_urls.add(ck)
                    use_counts[ck] = shot_idx + 1
                    log.info("Selected scene image (exact match, shot %d): %s", use_counts[ck], url)
                    return True

                is_subj = (
                    verified_cache[ck]
                    if ck in verified_cache
                    else verify_image_with_gemini(
                        output, title, voice_text, hint, strict_hint=False
                    )
                )
                verified_cache[ck] = is_subj
                if is_subj:
                    pool.append((ck, url, raw))
            except Exception as exc:
                log.warning("Image candidate failed (%s): %s", url, exc)
        return False
            src = load_image_bytes(response.content)
            if not is_usable_photo(src):
                continue

    if _scan(ranked, 14, allow_reuse_strict=False):
        return
            temp = output.with_name(f"fallback_{seed}.jpg")
            src.convert("RGB").save(temp, "JPEG", quality=90)
            verdict = judge_image_with_gemini(temp, article, research, scene)
            temp.unlink(missing_ok=True)

    detail_focus = any(
        k in f"{hint} {voice_text}".lower()
        for k in ("case back", "caseback", "hinged", "movement", "calibre", "caliber", "rotor", "engraving")
    )
    if detail_focus or not pool:
        extra = fetch_watch_fallback_images(title, hint, view)
        if extra and _scan(extra, len(extra), allow_reuse_strict=False):
            return
            if verdict.get("score", 0) >= 60:
                compose_photo(src, output, variant=seed % 5)
                used_urls.add(url)
                log.info("Selected article fallback image: %s", url)
                return url

    if pool:
        fresh = [p for p in pool if p[0] not in used_urls]
        ck, url, raw = fresh[0] if fresh else min(pool, key=lambda p: use_counts.get(p[0], 0))
        shot_idx = use_counts.get(ck, 0)
        compose_photo(_open_bytes(raw), output, variant=shot_idx)
        used_urls.add(ck)
        use_counts[ck] = shot_idx + 1
        log.info("Selected verified watch image (shot %d): %s", use_counts[ck], url)
        return
        except Exception as exc:
            log.warning("Fallback image failed: %s", exc)

    log.warning("No vision-verified watch photo for scene %s; using editorial backdrop.", seed)
    log.error("No usable image found for scene. Using designed backdrop.")
make_backdrop(output, seed)
    return ""


# ============================================================
# TTS
# ============================================================

def tts_mp3(text, output):
    """Neural voiceover via edge-tts."""
spoken = prep_spoken_text(text)
output.unlink(missing_ok=True)

@@ -1131,156 +1368,228 @@ def tts_mp3(text, output):
for voice in voices:
for attempt in range(2):
try:
                cmd = ["edge-tts", "--voice", voice, "--text", spoken, "--write-media", str(output)]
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
                log.warning("edge-tts (%s) attempt %d failed: %s", voice, attempt + 1, exc)
                time.sleep(2 * (attempt + 1))
                log.warning("TTS %s attempt %d: %s", voice, attempt + 1, exc)
                time.sleep(2)

    log.error("TTS failed; creating silent audio fallback.")
run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
        "-t", "6", "-c:a", "libmp3lame", "-b:a", "128k", str(output),
        "ffmpeg", "-y", "-f", "lavfi", "-i",
        "anullsrc=r=44100:cl=stereo", "-t", "6",
        "-c:a", "libmp3lame", "-b:a", "128k", str(output),
], timeout=30)


def audio_duration(mp3):
    res = subprocess.run(
    result = subprocess.run(
["ffmpeg", "-i", str(mp3)],
stdout=subprocess.PIPE,
stderr=subprocess.PIPE,
text=True,
timeout=30,
)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", res.stderr)
    return max(2.0, int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))) if m else 8.0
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
        if p.is_file() and p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg", ".flac"}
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
    h, m, s = int(sec // 3600), int((sec % 3600) // 60), int(sec % 60)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = int(sec % 60)
cs = int((sec - int(sec)) * 100)
return f"{h}:{m:02}:{s:02}.{cs:02}"


def caption_chunks(text, max_words=4):
    chunks, cur = [], []
    for w in text.split():
        cur.append(w)
        if len(cur) >= max_words or re.search(r"[.,!?;:]$", w):
            chunks.append(" ".join(cur))
            cur = []
    if cur:
        if chunks and len(cur) == 1:
            chunks[-1] += " " + cur[0]
        else:
            chunks.append(" ".join(cur))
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
    chunks = caption_chunks(text)
    weights = [len(c) + 4 for c in chunks]
    total = float(sum(weights))
    pop = r"{\fad(60,0)\fscx88\fscy88\t(0,140,\fscx100\fscy100)}"
    chunks = caption_chunks(text, max_words=4)
    total_words = max(1, len(text.split()))
events = []
    t = 0.0
    for ch, w in zip(chunks, weights):
        t0, t1 = t, t + dur * (w / total)
        t = t1
        safe = ch.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
        events.append(f"Dialogue: 0,{ass_time(t0)},{ass_time(t1)},Caption,,0,0,0,,{pop}{safe}")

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
        f"Dialogue: 0,{ass_time(0)},{ass_time(dur)},Brand,,0,0,0,,THE CHRONO ARCHIVE"
        f"Dialogue: 0,{ass_time(0)},{ass_time(dur)},Brand,,0,0,0,,"
        "THE CHRONO ARCHIVE"
)

header = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 2\n"
        "[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
        "Style: Caption,DejaVu Sans,72,&H00FFFFFF,&H0000FFFF,&H00101010,&H99000000,1,0,0,0,100,100,0,0,1,5,2,2,90,90,340,1\n"
        "Style: Brand,DejaVu Serif,32,&H005AA1C8,&H0000FFFF,&H00101010,&H00000000,1,0,0,0,100,100,8,0,1,3,0,8,60,60,150,1\n"
        "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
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


def render_scene_clip(jpg_path, mp3_path, ass_path, dur, out_mp4, idx, music_track=None):
# ============================================================
# VIDEO RENDERING
# ============================================================

def render_scene_clip(
    jpg_path, mp3_path, ass_path, dur, out_mp4, idx, music_track=None
):
total_frames = max(1, int(round(dur * FPS)))
denom = max(1, total_frames - 1)

    if idx % 2 == 1:
        zoom_expr = f"1.0+0.05*(1-cos(PI*on/{denom}))/2"
        x_expr = f"(iw-iw/zoom)*(0.46+0.08*on/{denom})"
    if idx % 2:
        zoom_expr = f"1.0+0.045*(1-cos(PI*on/{denom}))/2"
        x_expr = f"(iw-iw/zoom)*(0.40+0.20*on/{denom})"
else:
        zoom_expr = f"1.05-0.05*(1-cos(PI*on/{denom}))/2"
        x_expr = f"(iw-iw/zoom)*(0.54-0.08*on/{denom})"
    y_expr = "(ih-ih/zoom)*0.46"
        zoom_expr = f"1.045-0.045*(1-cos(PI*on/{denom}))/2"
        x_expr = "(iw-iw/zoom)/2"

    y_expr = "(ih-ih/zoom)/2"

vf = (
f"scale=4320:-2:flags=lanczos,"
        f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':d={total_frames}:s={WIDTH}x{HEIGHT}:fps={FPS},"
        f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':"
        f"d={total_frames}:s={WIDTH}x{HEIGHT}:fps={FPS},"
f"subtitles={ass_path.as_posix()},format=yuv420p,setsar=1"
)

    fade_out_st = max(0.0, dur - 0.9)
    gain = max(0.05, min(0.65, MUSIC_GAIN))
    fade_out_start = max(0.0, dur - 0.9)
    gain = max(0.02, min(0.65, MUSIC_GAIN))

    inputs = ["-loop", "1", "-i", str(jpg_path), "-i", str(mp3_path)]

if music_track:
        inputs = ["-loop", "1", "-i", str(jpg_path), "-i", str(mp3_path), "-stream_loop", "-1", "-i", str(music_track)]
        music_filter = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=1.08[voice];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"atrim=0:{dur:.3f},asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.7,afade=t=out:st={fade_out_st:.3f}:d=0.9[music];"
            f"[voice][music]amix=inputs=2:duration=first:weights=1.0 {gain:.3f}:normalize=0[aout]"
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
        inputs = ["-loop", "1", "-i", str(jpg_path), "-i", str(mp3_path)]
        chord_expr = (
            "(0.036*sin(2*PI*110*t)*(0.85+0.15*sin(2*PI*0.18*t))"
            "+0.028*sin(2*PI*164.81*t)*(0.85+0.15*cos(2*PI*0.13*t))"
            "+0.022*sin(2*PI*246.94*t)*(0.85+0.15*sin(2*PI*0.21*t))"
            "+0.015*sin(2*PI*329.63*t))"
        chord = (
            "0.035*sin(2*PI*110*t)+"
            "0.025*sin(2*PI*164.81*t)+"
            "0.020*sin(2*PI*246.94*t)+"
            "0.012*sin(2*PI*329.63*t)"
)
        music_filter = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=1.08[voice];"
            f"aevalsrc='{chord_expr}':s=44100:c=stereo:d={dur:.3f},"
            f"lowpass=f=480,afade=t=in:st=0:d=0.7,afade=t=out:st={fade_out_st:.3f}:d=0.9[music];"
            f"[voice][music]amix=inputs=2:duration=first:weights=1.0 {gain:.3f}:normalize=0[aout]"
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
        "-filter_complex", f"{vf}[vout];{music_filter}",
        "-filter_complex", f"{vf}[vout];{audio_filter}",
"-map", "[vout]",
"-map", "[aout]",
"-t", f"{dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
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
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
            "-pix_fmt", "yuv420p",
"-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
"-movflags", "+faststart", str(out_mp4),
], timeout=240)
@@ -1301,11 +1610,16 @@ def concat_clips_with_xfade(clips, durations, out_mp4):
offset = max(0.0, elapsed - d)
v_next = f"[v{i}]"
a_next = f"[a{i}]"
        tr = transitions[(i - 1) % len(transitions)]
        transition = transitions[(i - 1) % len(transitions)]

parts.append(
            f"{v_prev}[{i}:v]xfade=transition={tr}:duration={d:.3f}:offset={offset:.3f},format=yuv420p{v_next}"
            f"{v_prev}[{i}:v]xfade=transition={transition}:"
            f"duration={d:.3f}:offset={offset:.3f},format=yuv420p{v_next}"
)
        parts.append(f"{a_prev}[{i}:a]acrossfade=d={d:.3f}:c1=tri:c2=tri{a_next}")
        parts.append(
            f"{a_prev}[{i}:a]acrossfade=d={d:.3f}:c1=tri:c2=tri{a_next}"
        )

v_prev = v_next
a_prev = a_next
elapsed = offset + durations[i]
@@ -1318,423 +1632,344 @@ def concat_clips_with_xfade(clips, durations, out_mp4):
"-filter_complex", ";".join(parts),
"-map", v_prev,
"-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19",
        "-pix_fmt", "yuv420p",
"-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart",
        str(out_mp4),
    ], timeout=300)
        "-movflags", "+faststart", str(out_mp4),
    ], timeout=360)


# ===================== GRID MODE =====================

def plan_grid(used_titles, used_models):
    if TOPIC_QUERY:
        d = gemini_json(
            f'Pick 6 distinct, real, well-photographed wristwatch models for an Instagram grid post about: "{TOPIC_QUERY}". '
            f"Avoid these already used: {sorted(used_models)[:40]}. "
            'Return JSON only: {"title":"punchy, max 7 words, lowercase ok, no hype cliches",'
            '"hook":"one casual line asking followers to pick a favorite",'
            '"watches":[{"brand":"","model":""}]}',
            temperature=0.9,
        )
        w = (d or {}).get("watches") or []
        if len(w) >= 6 and all(x.get("brand") and x.get("model") for x in w[:6]):
            return (
                clean_text(d.get("title")) or TOPIC_QUERY,
                clean_text(d.get("hook")),
                [(clean_text(x["brand"]), clean_text(x["model"])) for x in w[:6]],
            )
    fresh = [t for t in GRID_THEMES if t not in used_titles] or list(GRID_THEMES)
    title = random.choice(fresh)
    pool = [p for p in GRID_THEMES[title] if p[1] not in used_models] or GRID_THEMES[title]
    picks = random.sample(pool, min(6, len(pool)))
    while len(picks) < 6:
        picks.append(random.choice(GRID_THEMES[title]))
    return title, "Which one is #1 for you?", picks


def commons_image(brand, model, tmp, tried):
    try:
        r = SESSION.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query", "generator": "search", "format": "json",
                "gsrsearch": f"{brand} {model} watch", "gsrnamespace": 6, "gsrlimit": 14,
                "prop": "imageinfo", "iiprop": "url|size|mime", "iiurlwidth": 1000,
            },
            headers={"Referer": "https://commons.wikimedia.org/"},
            timeout=25,
        )
        pages = r.json().get("query", {}).get("pages", {})
    except Exception as exc:
        log.warning("Commons search failed: %s", exc)
        return None
    urls = []
    for p in pages.values():
        ii = (p.get("imageinfo") or [{}])[0]
        if (
            ii.get("mime") in ("image/jpeg", "image/png")
            and ii.get("width", 0) >= 360
            and ii.get("height", 0) >= 260
        ):
            urls.append(ii.get("thumburl") or ii.get("url"))
    random.shuffle(urls)
    for url in urls[:7]:
        ck = _canon_url(url)
        if not url or not ck or ck in tried:
            continue
        tried.add(ck)
        try:
            resp = SESSION.get(url, headers={"Referer": "https://commons.wikimedia.org/"}, timeout=30)
            if not resp.ok or len(resp.content) < 12000:
                continue
            im = ImageOps.exif_transpose(Image.open(io.BytesIO(resp.content))).convert("RGB")
            if not is_usable_photo(im):
                continue
            im.save(tmp, "JPEG", quality=88)
            if verify_image_with_gemini(tmp, f"{brand} {model} wristwatch", "", f"{brand} {model}", strict_hint=False):
                return im
        except Exception as exc:
            log.warning("Grid image candidate failed: %s", exc)
    return None


def render_grid(title, watches, out):
    canvas = Image.new("RGB", (GW, GH), G_BG)
    d = ImageDraw.Draw(canvas)
    m, gap, header = 30, 20, 200
    cw = (GW - 2 * m - 2 * gap) // 3
    ch = (GH - header - m - gap) // 2

    brand = "THE CHRONO ARCHIVE"
    bf = _font(SERIF, 34)
    ws = [d.textlength(c, font=bf) for c in brand]
    x = (GW - (sum(ws) + 7 * (len(brand) - 1))) / 2
    for c, w in zip(brand, ws):
        d.text((x, 34), c, font=bf, fill=G_GOLD)
        x += w + 7
    d.text(
        (GW / 2, 112),
        title.upper(),
        font=_fit(d, title.upper(), SERIF, GW - 100, 46, 26),
        fill=G_WHITE,
        anchor="mm",
    )
    d.line([(GW / 2 - 60, 160), (GW / 2 + 60, 160)], fill=G_GOLD, width=3)

    for i, w in enumerate(watches):
        cx, cy = m + (i % 3) * (cw + gap), header + (i // 3) * (ch + gap)
        if w["img"] is not None:
            im = ImageOps.autocontrast(w["img"], cutoff=1)
            im = ImageEnhance.Color(im).enhance(0.85)
            im = Image.blend(im, Image.new("RGB", im.size, (120, 84, 44)), 0.12)
            tile = ImageOps.fit(im, (cw, ch), Image.Resampling.LANCZOS)
        else:
            tile = Image.new("RGB", (cw, ch), (52, 40, 31))
        canvas.paste(tile, (cx, cy))
        gh = 150
        grad = Image.new("L", (cw, gh))
        gd = ImageDraw.Draw(grad)
        for yy in range(gh):
            gd.line([(0, yy), (cw, yy)], fill=int(235 * (yy / gh) ** 1.4))
        canvas.paste(Image.new("RGB", (cw, gh), G_INK), (cx, cy + ch - gh), grad)
        d = ImageDraw.Draw(canvas)
        d.text(
            (cx + 14, cy + ch - 62),
            w["brand"].upper(),
            font=_fit(d, w["brand"].upper(), SANS, cw - 28, 20, 12),
            fill=G_GOLD,
        )
        d.text(
            (cx + 14, cy + ch - 34),
            w["model"],
            font=_fit(d, w["model"], SERIF, cw - 28, 28, 16),
            fill=G_WHITE,
        )
        d.ellipse([cx + 14, cy + 14, cx + 70, cy + 70], fill=G_GOLD)
        d.text((cx + 42, cy + 42), str(i + 1), font=_font(SERIF, 34), fill=G_INK, anchor="mm")

    d.text((GW / 2, GH - 12), "@chrono_archivist", font=_font(SANS, 20), fill=G_GOLD, anchor="mb")
    canvas.save(out, "JPEG", quality=94)


def grid_caption(title, hook, watches):
    d = gemini_json(
        "Write a short, natural Instagram caption (2 sentences max, first person, no cliches like "
        "'timeless', 'game changer', 'elevate') for a numbered grid of these watches, ending by inviting "
        f"people to comment their number. Grid title: {title}. Watches: "
        + ", ".join(f"{i + 1}. {b} {m}" for i, (b, m) in enumerate(watches))
        + '. Return JSON only: {"caption":"..."}',
        temperature=0.8,
    )
    intro = clean_text((d or {}).get("caption")) or f"{title}. {hook}"
    lines = [intro, ""] + [f"{i + 1}. {b} {m}" for i, (b, m) in enumerate(watches)]
    lines += ["", "#watches #watchcollector #horology #watchesofinstagram #watchnerd #vintagewatches #chronoarchive"]
    return "\n".join(lines)[:2200]


# --- PUBLISHING ---
# ============================================================
# GITHUB RELEASE
# ============================================================

def upload_release_asset(file_path):
if not (GH_TOKEN and REPO):
return ""
    p = Path(file_path)

    path = Path(file_path)
    env = os.environ.copy()
    env["GH_TOKEN"] = GH_TOKEN

run([
        "gh", "release", "upload", "latest-reel", str(p),
        "gh", "release", "upload", "latest-reel", str(path),
"--repo", REPO, "--clobber",
], timeout=120)
    return f"https://github.com/{REPO}/releases/download/latest-reel/{p.name}"

    return f"https://github.com/{REPO}/releases/download/latest-reel/{path.name}"


# ============================================================
# INSTAGRAM
# ============================================================

def publish_reel_to_instagram(video_url, caption):
    if not (PUBLISH and IG_USER_ID and IG_ACCESS_TOKEN and video_url):
    if not (PUBLISH and IG_USER_ID and IG_TOKEN and video_url):
log.info("Instagram Reel publishing skipped.")
return

    create_r = SESSION.post(
    create = SESSION.post(
f"{GRAPH_API_BASE}/{IG_USER_ID}/media",
data={
"media_type": "REELS",
"video_url": video_url,
"caption": caption[:2200],
"share_to_feed": "true",
            "access_token": IG_ACCESS_TOKEN,
            "access_token": IG_TOKEN,
},
        timeout=30,
        timeout=40,
)
    if not create_r.ok:
        raise RuntimeError(f"Instagram container creation failed ({create_r.status_code}): {create_r.text}")
    if not create.ok:
        raise RuntimeError(
            f"Instagram Reel container failed: {create.status_code} {create.text}"
        )

    creation_id = create_r.json().get("id")
    creation_id = create.json().get("id")
if not creation_id:
        raise RuntimeError(f"Instagram container creation returned no id: {create_r.text}")
        raise RuntimeError("Instagram returned no Reel creation ID.")

for _ in range(36):
time.sleep(10)
        status_r = SESSION.get(
        status = SESSION.get(
f"{GRAPH_API_BASE}/{creation_id}",
            params={"fields": "status_code", "access_token": IG_ACCESS_TOKEN},
            timeout=20,
            params={"fields": "status_code", "access_token": IG_TOKEN},
            timeout=25,
)
        if not status_r.ok:
            raise RuntimeError(f"Instagram container status failed ({status_r.status_code}): {status_r.text}")
        code = status_r.json().get("status_code")
        status.raise_for_status()
        code = status.json().get("status_code")

if code == "FINISHED":
break
if code == "ERROR":
            raise RuntimeError(f"Instagram Reel container error: {status_r.text}")
            raise RuntimeError(f"Instagram Reel processing error: {status.text}")
else:
        raise RuntimeError("Instagram Reel container timed out waiting for FINISHED")
        raise RuntimeError("Instagram Reel processing timed out.")

    pub_r = SESSION.post(
    publish = SESSION.post(
f"{GRAPH_API_BASE}/{IG_USER_ID}/media_publish",
        data={"creation_id": creation_id, "access_token": IG_ACCESS_TOKEN},
        timeout=30,
        data={"creation_id": creation_id, "access_token": IG_TOKEN},
        timeout=40,
)
    if not pub_r.ok:
        raise RuntimeError(f"Instagram media_publish failed ({pub_r.status_code}): {pub_r.text}")
    log.info("PUBLISHED TO INSTAGRAM REELS: %s", pub_r.json())
    publish.raise_for_status()
    log.info("PUBLISHED REEL: %s", publish.json())


def publish_image_to_instagram(image_url, caption):
    if not (PUBLISH and IG_USER_ID and IG_ACCESS_TOKEN and image_url):
        log.info("Instagram image publish skipped.")
        return
    c = SESSION.post(
        f"{GRAPH_API_BASE}/{IG_USER_ID}/media",
        data={"image_url": image_url, "caption": caption[:2200], "access_token": IG_ACCESS_TOKEN},
        timeout=30,
    )
    if not c.ok or not c.json().get("id"):
        raise RuntimeError(f"IG image container failed ({c.status_code}): {c.text}")
    cid = c.json()["id"]
    for _ in range(12):
        time.sleep(5)
        s = SESSION.get(
            f"{GRAPH_API_BASE}/{cid}",
            params={"fields": "status_code", "access_token": IG_ACCESS_TOKEN},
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
        if s.ok and s.json().get("status_code") == "FINISHED":
            break
        if s.ok and s.json().get("status_code") == "ERROR":
            raise RuntimeError(f"Instagram image container error: {s.text}")
    pub_r = SESSION.post(
        f"{GRAPH_API_BASE}/{IG_USER_ID}/media_publish",
        data={"creation_id": cid, "access_token": IG_ACCESS_TOKEN},
        timeout=30,
    )
    if not pub_r.ok:
        raise RuntimeError(f"Instagram image media_publish failed ({pub_r.status_code}): {pub_r.text}")
    log.info("PUBLISHED GRID TO INSTAGRAM: %s", pub_r.json())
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

# --- ORCHESTRATION ---

def build_single_reel(candidates, picked_urls, batch_idx, total_reels):
    article = choose_article(candidates, picked_urls, topic_query=TOPIC_QUERY)
    candidate = choose_article(candidates, picked_urls, TOPIC_QUERY)

    article = scrape_article(candidate)
if article.get("url"):
picked_urls.add(article["url"])
        save_used(article["url"], title=article.get("title") or "")
        save_used(article["url"])

    if len(article.get("text", "")) < 200:
        log.warning("Article is short; proceeding with available content.")

    # --------------------------------------------------------
    # CRITICAL ORDER:
    # READ FULL ARTICLE -> ANALYZE -> WRITE SCRIPT -> SEARCH IMAGES
    # --------------------------------------------------------

    log.info("=" * 70)
    log.info("READING AND ANALYZING FULL ARTICLE")
    log.info("TITLE: %s", article["title"])
    log.info("URL: %s", article["url"])
    log.info("ARTICLE TEXT LENGTH: %d", len(article.get("text", "")))
    log.info("=" * 70)

    script = generate_script(article, topic_query=TOPIC_QUERY, batch_idx=batch_idx)
    _, used_keys, _ = load_used_entries()
    script_key = watch_subject_key(
        title=script.get("title") or article.get("title") or "",
        url=article.get("url") or "",
    research = analyze_entire_article(article)

    (WORK / "last_article_analysis.json").write_text(
        json.dumps(research, indent=2, ensure_ascii=False),
        encoding="utf-8",
)
    if script_key and script_key in used_keys:
        log.warning("Generated script matches previously used watch key %r; continuing with run.", script_key)

    log.info("ARTICLE ANALYSIS COMPLETE")
    log.info("SUBJECT: %s", research.get("primary_subject"))
    log.info("WATCH: %s %s %s", research.get("brand"), research.get("model"), research.get("reference"))

    # The scriptwriter receives article text AND the full research result.
    script = generate_script(article, research, topic_query=TOPIC_QUERY)

music_track = pick_local_music_track()

run_id = hashlib.sha256(
f"{datetime.now(timezone.utc).isoformat()}-{batch_idx}-{article['url']}".encode()
).hexdigest()[:10]

scene_dir = WORK / run_id
scene_dir.mkdir(parents=True, exist_ok=True)

used_urls = set()
verified_cache = {}
    use_counts = {}
scene_mp4s = []
scene_durs = []

    for idx, sc in enumerate(script["scenes"][:5], 1):
        voice_text = str(sc.get("voice") or "").strip() or "Watchmakers keep pushing boundaries."
        view_pref = str(sc.get("view") or ("back" if idx in (3, 4) else "front")).lower()
        photo_hint = str(sc.get("photo_hint") or article.get("title") or "").strip()

        mp3 = scene_dir / f"s{idx}.mp3"
        jpg = scene_dir / f"s{idx}.jpg"
        ass = scene_dir / f"s{idx}.ass"
        out_mp4 = scene_dir / f"s{idx}.mp4"

        tts_mp3(voice_text, mp3)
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

        # Independently search and judge images for this scene.
download_scene_image(
            article.get("images", []),
            photo_hint,
            article.get("title") or "",
            view_pref,
            voice_text,
            article,
            research,
            scene,
jpg,
used_urls,
verified_cache,
seed=idx + batch_idx,
            use_counts=use_counts,
)
        write_ass(voice_text, dur, ass)
        render_scene_clip(jpg, mp3, ass, dur, out_mp4, idx, music_track=music_track)
        scene_mp4s.append(out_mp4)

        write_ass(voice, dur, ass)
        render_scene_clip(
            jpg, mp3, ass, dur, mp4, idx, music_track=music_track
        )

        scene_mp4s.append(mp4)
scene_durs.append(dur)

stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out_name = f"{stamp}-b{batch_idx + 1}-hodinkee-reel.mp4"
    final_mp4 = REELS / out_name
    filename = f"{stamp}-b{batch_idx + 1}-chrono-reel.mp4"
    final_mp4 = REELS / filename

concat_clips_with_xfade(scene_mp4s, scene_durs, final_mp4)

    caption = str(script.get("caption") or "").strip()
    (REELS / out_name.replace(".mp4", ".json")).write_text(
        json.dumps(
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
                "mode": "reel",
                "batch_index": batch_idx + 1,
                "batch_total": total_reels,
                "topic_query": TOPIC_QUERY,
                "title": script.get("title"),
                "caption": caption,
                "article_url": article["url"],
                "script": script,
            },
            indent=2,
        ),
                "scene": i + 1,
                "voice": script["scenes"][i].get("voice"),
                "hint": script["scenes"][i].get("photo_hint"),
                "image_search": script["scenes"][i].get("image_search"),
            }
            for i in range(len(script["scenes"]))
        ],
    }

    json_path = REELS / filename.replace(".mp4", ".json")
    json_path.write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False),
encoding="utf-8",
)

    if PUBLISH and IG_USER_ID and IG_ACCESS_TOKEN:
        hosted_url = upload_release_asset(final_mp4) or (
            f"{PUBLIC_REEL_BASE_URL}/{out_name}" if PUBLIC_REEL_BASE_URL else ""
        )
    if PUBLISH and IG_USER_ID and IG_TOKEN:
        hosted_url = upload_release_asset(final_mp4)
        if not hosted_url and PUBLIC_REEL_BASE_URL:
            hosted_url = f"{PUBLIC_REEL_BASE_URL}/{filename}"
publish_reel_to_instagram(hosted_url, caption)
    else:
        publish_reel_to_instagram("", caption)

    log.info("DONE REEL (%d/%d): %s", batch_idx + 1, total_reels, final_mp4)
    log.info("FINISHED REEL %d/%d: %s", batch_idx + 1, total_reels, final_mp4)
    return final_mp4


def build_single_grid(used_titles, used_models, batch_idx, total_posts):
    title, hook, picks = plan_grid(used_titles, used_models)
    used_titles.add(title)
# ============================================================
# MAIN
# ============================================================

    run_id = hashlib.sha256(
        f"grid-{datetime.now(timezone.utc).isoformat()}-{batch_idx}".encode()
    ).hexdigest()[:10]
    grid_work = WORK / run_id
    grid_work.mkdir(parents=True, exist_ok=True)

    tried = set()
    watches = []
    for idx, (brand, model) in enumerate(picks[:6], 1):
        used_models.add(model)
        tmp_img = grid_work / f"g{idx}.jpg"
        img = commons_image(brand, model, tmp_img, tried)
        tmp_img.unlink(missing_ok=True)
        watches.append({"brand": brand, "model": model, "img": img})
def main():
    WORK.mkdir(parents=True, exist_ok=True)
    REELS.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out_name = f"{stamp}-b{batch_idx + 1}-chrono-grid.jpg"
    final_jpg = REELS / out_name
    render_grid(title, watches, final_jpg)
    if not GEMINI_KEY:
        log.warning("GEMINI_KEY missing: article analysis and visual judging unavailable.")

    caption = grid_caption(title, hook, picks[:6])
    (REELS / out_name.replace(".jpg", ".json")).write_text(
        json.dumps(
            {
                "mode": "grid",
                "batch_index": batch_idx + 1,
                "batch_total": total_posts,
                "topic_query": TOPIC_QUERY,
                "title": title,
                "hook": hook,
                "caption": caption,
                "watches": [{"brand": b, "model": m} for b, m in picks[:6]],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    token_ok = check_instagram_token()

    if PUBLISH and IG_USER_ID and IG_ACCESS_TOKEN:
        hosted_url = upload_release_asset(final_jpg) or (
            f"{PUBLIC_REEL_BASE_URL}/{out_name}" if PUBLIC_REEL_BASE_URL else ""
        )
        publish_image_to_instagram(hosted_url, caption)
    else:
        publish_image_to_instagram("", caption)
    candidates = fetch_candidates()
    if not candidates:
        raise RuntimeError("No Hodinkee articles discovered.")

    log.info("DONE GRID (%d/%d): %s", batch_idx + 1, total_posts, final_jpg)
    picked_urls = set()

    for i in range(REEL_COUNT):
        log.info(
            "GENERATING REEL %d/%d — topic=%r",
            i + 1, REEL_COUNT, TOPIC_QUERY,
        )

def main():
    WORK.mkdir(parents=True, exist_ok=True)
    REELS.mkdir(parents=True, exist_ok=True)
        build_single_reel(
            candidates,
            picked_urls,
            batch_idx=i,
            total_reels=REEL_COUNT,
        )

    candidates = fetch_candidates() if CONTENT_MODE != "grid" else []
    picked_urls = set()
    used_titles = set()
    used_models = set()
        if i + 1 < REEL_COUNT and PUBLISH and IG_USER_ID and IG_TOKEN:
            time.sleep(8)

    for i in range(REEL_COUNT):
        if CONTENT_MODE == "grid":
            log.info("Generating Grid %d of %d (topic=%r)...", i + 1, REEL_COUNT, TOPIC_QUERY)
            build_single_grid(used_titles, used_models, batch_idx=i, total_posts=REEL_COUNT)
        else:
            log.info("Generating Reel %d of %d (topic=%r)...", i + 1, REEL_COUNT, TOPIC_QUERY)
            build_single_reel(candidates, picked_urls, batch_idx=i, total_reels=REEL_COUNT)

        if i + 1 < REEL_COUNT and PUBLISH and IG_USER_ID and IG_ACCESS_TOKEN:
            time.sleep(5)
    if not token_ok:
        log.error("Reels were generated, but Instagram publishing was disabled due to invalid token.")


if __name__ == "__main__":
