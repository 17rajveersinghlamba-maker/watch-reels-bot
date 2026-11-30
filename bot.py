#!/usr/bin/env python3
"""THE CHRONO ARCHIVE — Watch-story Reel + Grid generator.

REEL: Watch articles -> grounded 5-scene script -> AI vision image check
      (with same-watch multi-angle expansion) -> neural TTS + subtle music bed
      -> full-bleed editorial render + crossfades -> loudness-normalised mix
      -> GitHub Release asset -> Instagram Reels publish.
GRID: 3x2 numbered watch grid (1080x1350) -> watch photos -> Gemini vision check
      -> JPG + JSON -> optional Instagram IMAGE publish.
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
from urllib.parse import urljoin, urlparse

import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
REELS = ROOT / "reels"
MUSIC_DIR = ROOT / "music"
USED_FILE = REELS / "used_articles.json"

GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-4-hydrogen",
    "gemini-2.5-flash",
]
VISION_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-2.5-flash",
]

CONTENT_MODE = os.getenv("CONTENT_MODE", "reel").strip().lower()
PUBLISH = os.getenv("PUBLISH", "true").strip().lower() != "false"
REEL_COUNT = max(1, min(10, int(os.getenv("REEL_COUNT", "1").strip() or "1")))
TOPIC_QUERY = os.getenv("TOPIC_QUERY", "").strip()

TTS_VOICE = os.getenv("TTS_VOICE", "en-US-AndrewNeural").strip()
TTS_RATE = os.getenv("TTS_RATE", "+3%").strip()
TTS_PITCH = os.getenv("TTS_PITCH", "-2Hz").strip()
MUSIC_GAIN = float(os.getenv("MUSIC_GAIN", "0.24").strip() or "0.24")

EDGE_VOICES = [
    TTS_VOICE if "-" in TTS_VOICE else "en-US-AndrewNeural",
    "en-US-AndrewNeural",
    "en-US-BrianNeural",
    "en-US-ChristopherNeural",
    "en-US-GuyNeural",
]

IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_ACCESS_TOKEN = os.getenv("IG_ACCESS_TOKEN", "").strip().strip('"').strip("'")
GRAPH_API_BASE = os.getenv("GRAPH_API_BASE", "https://graph.facebook.com/v27.0").rstrip("/")
PUBLIC_REEL_BASE_URL = os.getenv("PUBLIC_REEL_BASE_URL", "").strip().rstrip("/")
GH_TOKEN = os.getenv("GH_TOKEN", "").strip()
REPO = os.getenv("REPO", "").strip()

WIDTH, HEIGHT, FPS = 1080, 1920, 30
GRID_W, GRID_H = 1080, 1350
XFADE_SEC = 0.25
MIN_ARTICLE_CHARS = 250
LOUDNORM = "loudnorm=I=-14:TP=-1.5:LRA=11"

FEED_SOURCES = [
    ("https://www.hodinkee.com/articles/rss.xml", "https://www.hodinkee.com/"),
    ("https://www.hodinkee.com/feed", "https://www.hodinkee.com/"),
    ("https://www.fratellowatches.com/feed/", "https://www.fratellowatches.com/"),
    ("https://monochrome-watches.com/feed/", "https://monochrome-watches.com/"),
    ("https://wornandwound.com/feed/", "https://wornandwound.com/"),
    ("https://www.ablogtowatch.com/feed/", "https://www.ablogtowatch.com/"),
]

ARTICLE_DOMAINS = (
    "hodinkee.com",
    "fratellowatches.com",
    "monochrome-watches.com",
    "wornandwound.com",
    "ablogtowatch.com",
)

KNOWN_WATCH_BRANDS = {
    "rolex", "omega", "tudor", "seiko", "grand-seiko", "grand seiko", "citizen",
    "orient", "tuseno", "tusenö", "fossil", "cartier", "longines", "tissot",
    "hamilton", "casio", "g-shock", "gshock", "iwc", "breitling", "tag-heuer",
    "tag heuer", "zenith", "patek", "audemars", "vacheron", "jaeger", "blancpain",
    "breguet", "girard-perregaux", "panerai", "bell-ross", "bell ross", "sinn",
    "damasko", "nomos", "junghans", "oris", "ball", "mido", "certina", "rado",
    "bulova", "timex", "anoma", "f-p-journe", "journe", "laurent-ferrier", "laurent ferrier",
    "mb-f", "de-bethune", "h-moser", "moser", "baltic", "farer", "christopher-ward",
    "christopher ward", "halios", "zelos", "traska", "lorier", "serica", "atelier-wen",
}

BAD_IMAGE_TERMS = (
    "logo", "avatar", "icon", "sprite", "author", "badge", "collage",
    "comparison", "banner", "header", "sponsor", "promo", "newsletter",
    "shop-banner", "related", "placeholder", "recommended", "trending",
    "more-stories", "sidebar",
)

SKIP_STORY_TERMS = (
    "podcast", "business-of-watches", "business of watches", "talking watches",
    "newsletter", "gift-guide", "gift guide", "giveaway", "sweepstakes", "hodinkee-radio",
)

NON_RASTER_EXTS = (
    ".pdf", ".djvu", ".tif", ".tiff", ".svg", ".webm", ".ogg",
    ".ogv", ".mp3", ".mp4", ".wav", ".flac", ".avi", ".mov",
)

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": "https://www.hodinkee.com/",
})

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
log = logging.getLogger("chrono")


def run(cmd, timeout=240, check=True, input_text=None):
    result = subprocess.run(
        [str(x) for x in cmd],
        input=input_text,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout,
    )
    if check and result.returncode:
        raise RuntimeError(
            f"Command failed ({result.returncode}): {' '.join(map(str, cmd))}\n"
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
    """Shape punctuation and phrasing so TTS sounds natural and conversational."""
    t = clean_text(text)
    t = t.replace(" — ", ", ")
    t = re.sub(r"\s+([,.!?])", r"\1", t)
    return t.strip()


def limit_scene(text, max_words=26):
    """Keep each scene short so the whole Reel lands around 30-40 seconds."""
    words = text.split()
    if len(words) <= max_words:
        return text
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
                return ImageFont.truetype(path, size=size)
            except Exception:
                continue
    return ImageFont.load_default()


class ArticleParser(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "aside"}
    RELATED_CONTAINERS = {
        "related", "recommended", "trending", "sidebar", "more-from", "promo", "newsletter"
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

    def _is_related_attrs(self, attrs):
        blob = " ".join([
            str(attrs.get("class") or ""),
            str(attrs.get("id") or ""),
            str(attrs.get("data-testid") or ""),
            str(attrs.get("aria-label") or ""),
        ]).lower()
        return any(tok in blob for tok in self.RELATED_CONTAINERS)

    def add_image(self, raw_url, context="", is_hero=False):
        if not raw_url or self.related_depth:
            return
        raw_url = raw_url.strip()
        if raw_url.startswith(("data:", "blob:")):
            return
        full = urljoin(self.base_url, raw_url)
        parsed = urlparse(full)
        if parsed.scheme not in ("http", "https") or not is_photo_url(full):
            return
        low = full.lower()
        if any(term in low for term in BAD_IMAGE_TERMS):
            return
        if full not in self.seen_images:
            self.seen_images.add(full)
            self.images.append({
                "url": full,
                "meta": clean_text(context + " " + full).lower(),
                "is_hero": is_hero,
            })

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attrs = dict(attrs)
        if tag in self.SKIP:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if self._is_related_attrs(attrs):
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
            if prop in ("og:title", "twitter:title") and not self.title:
                self.title = clean_text(attrs.get("content"))
        elif tag == "img":
            if self.related_depth:
                return
            recent_p = self.paragraphs[-1][-180:] if self.paragraphs else ""
            context = " ".join([
                attrs.get("alt", ""),
                attrs.get("title", ""),
                attrs.get("class", ""),
                recent_p,
            ])
            chosen_url = ""
            for key in ("src", "data-src", "data-lazy-src", "data-original"):
                if attrs.get(key):
                    chosen_url = attrs[key]
                    break
            srcset = attrs.get("srcset") or attrs.get("data-srcset")
            if srcset:
                candidates = []
                for item in srcset.split(","):
                    bits = item.strip().split()
                    if bits:
                        candidates.append(bits[0])
                if candidates:
                    chosen_url = candidates[-1]
            if chosen_url:
                is_hero = "hero" in chosen_url.lower() or "hero" in context.lower()
                self.add_image(chosen_url, context, is_hero=is_hero)
        elif tag == "a":
            href = attrs.get("href", "").strip()
            if href:
                full = urljoin(self.base_url, href)
                host = urlparse(full).netloc.lower()
                if (
                    any(dom in host for dom in ARTICLE_DOMAINS)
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
            paragraph = clean_text("".join(self.paragraph))
            if len(paragraph) >= 35:
                self.paragraphs.append(paragraph)

    def handle_data(self, data):
        if self.skip_depth or self.related_depth:
            return
        if self.in_h1:
            self.heading.append(data)
        if self.in_p:
            self.paragraph.append(data)


def today_utc_str():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def normalize_watch_key(title="", topic_query=""):
    raw = (topic_query or title or "").lower()
    raw = re.sub(r"[^a-z0-9\s-]", " ", raw)
    stop = {
        "hands", "on", "review", "introducing", "the", "and", "for", "with",
        "from", "watch", "watches", "hodinkee", "fratello", "monochrome",
        "worn", "wound", "ablogtowatch", "week", "wrist", "first", "look",
    }
    tokens = [t for t in raw.split() if len(t) > 1 and t not in stop]
    return " ".join(tokens[:5]) or re.sub(r"\s+", " ", raw).strip()[:40]


def _load_usage_store():
    try:
        data = json.loads(USED_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "urls": data.get("urls") if isinstance(data.get("urls"), list) else [],
                "daily": data.get("daily") if isinstance(data.get("daily"), list) else [],
            }
        if isinstance(data, list):
            return {"urls": data, "daily": []}
    except Exception:
        pass
    return {"urls": [], "daily": []}


def load_used():
    store = _load_usage_store()
    return set(store["urls"])


def used_today_keys():
    today = today_utc_str()
    store = _load_usage_store()
    return {
        str(entry.get("key", "")).strip()
        for entry in store["daily"]
        if isinstance(entry, dict) and entry.get("date") == today and entry.get("key")
    }


def save_used(url, title="", topic_query=""):
    if not url and not title and not topic_query:
        return
    REELS.mkdir(parents=True, exist_ok=True)
    store = _load_usage_store()
    urls = set(store["urls"])
    if url:
        urls.add(url)

    key = normalize_watch_key(title=title, topic_query=topic_query)
    today = today_utc_str()
    daily = [
        e for e in store["daily"]
        if isinstance(e, dict) and not (e.get("date") == today and e.get("key") == key)
    ]
    if key:
        daily.append({"date": today, "key": key, "url": url})

    USED_FILE.write_text(
        json.dumps(
            {
                "urls": sorted(urls)[-300:],
                "daily": daily[-300:],
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def fetch_candidates():
    candidates, seen = [], set()
    for feed, ref in FEED_SOURCES:
        try:
            response = SESSION.get(feed, headers={"Referer": ref}, timeout=18)
            if not response.ok or ("<item" not in response.text and "<entry" not in response.text):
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
                        "url": link,
                        "summary": desc[:1200],
                    })
        except Exception as exc:
            log.warning("RSS fetch failed for %s: %s", feed, exc)

    try:
        response = SESSION.get("https://www.hodinkee.com/latest", timeout=20)
        response.raise_for_status()
        parser = ArticleParser(response.url)
        parser.feed(response.text)
        for link in parser.links[:35]:
            if link not in seen:
                seen.add(link)
                candidates.append({
                    "title": "Hodinkee watch story",
                    "url": link,
                    "summary": "",
                })
    except Exception as exc:
        log.warning("Latest-page discovery failed: %s", exc)

    return candidates[:80]


def scrape_article(candidate):
    url = candidate["url"]
    host = urlparse(url).netloc.lower()
    ref = f"https://{host}/" if host else "https://www.hodinkee.com/"
    try:
        response = SESSION.get(url, headers={"Referer": ref}, timeout=25)
        response.raise_for_status()
        parser = ArticleParser(response.url)
        parser.feed(response.text)
        body = " ".join(parser.paragraphs)[:8000]
        title = parser.title or candidate.get("title") or "Watchmaking story"
        if len(body) < MIN_ARTICLE_CHARS:
            body = candidate.get("summary") or body or title
        return {
            "title": title,
            "url": response.url,
            "text": body,
            "images": parser.images[:35],
        }
    except Exception as exc:
        log.warning("Article scrape failed: %s", exc)
        return {
            "title": candidate.get("title") or "Watchmaking story",
            "url": url,
            "text": candidate.get("summary") or candidate.get("title") or "",
            "images": [],
        }


def choose_article(candidates, picked_urls, topic_query=""):
    used = load_used()
    today_keys = used_today_keys()
    q = (topic_query or "").strip()

    if q:
        if q.startswith("http://") or q.startswith("https://"):
            return {"title": "Selected Watch Story", "url": q, "summary": ""}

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
            key = normalize_watch_key(title=c.get("title", ""), topic_query=q)
            if c.get("url") in picked_urls:
                s -= 1000
            elif key and key in today_keys:
                s -= 250
            elif c.get("url") in used:
                s -= 15
            return s

        ranked = sorted(candidates, key=match_score, reverse=True)
        for c in ranked:
            if c.get("url") not in picked_urls and match_score(c) > -100:
                log.info("Matched topic '%s' -> %s", q, c.get("url"))
                return c

        for c in ranked:
            if c.get("url") not in picked_urls:
                log.info("No unposted match for '%s'; using best candidate %s", q, c.get("url"))
                return c

    filtered = [
        c for c in candidates
        if not any(t in f"{c.get('title', '')} {c.get('url', '')}".lower() for t in SKIP_STORY_TERMS)
    ] or candidates

    not_today = [
        c for c in filtered
        if c.get("url") not in picked_urls
        and normalize_watch_key(title=c.get("title", "")) not in today_keys
    ]
    fresh_not_today = [c for c in not_today if c.get("url") not in used]
    unpicked = [c for c in filtered if c.get("url") not in picked_urls]
    pool = fresh_not_today or not_today or unpicked or candidates
    if not pool:
        raise RuntimeError("No watch articles were discovered.")

    pool = sorted(
        pool,
        key=lambda c: (
            bool(c.get("summary")),
            len(c.get("summary", "")),
        ),
        reverse=True,
    )[:20]
    return random.choice(pool)


def extract_exact_watch_query(article_title="", photo_hint="", topic_query=""):
    """Extract a tight watch/model/calibre query for multi-angle lookup."""
    base = (topic_query or "").strip() if (topic_query and not topic_query.startswith("http")) else ""
    source_str = base or article_title or photo_hint
    cleaned = re.sub(r"[^A-Za-z0-9\s-]", " ", source_str)
    drop = {
        "hands", "on", "review", "introducing", "first", "look", "with", "the",
        "and", "for", "from", "watch", "watches", "hodinkee", "fratello",
        "monochrome", "worn", "wound", "ablogtowatch", "week", "wrist",
    }
    words = [w for w in cleaned.split() if len(w) > 1 and w.lower() not in drop]
    if not words:
        return ""
    return " ".join(words[:4])[:60]


def search_wikimedia_exact_watch(watch_query, limit=6):
    """Search Wikimedia Commons for photos matching the exact watch/model/calibre name."""
    q = clean_text(watch_query)
    if not q:
        return []
    found = []
    try:
        r = SESSION.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrnamespace": "6",
                "gsrsearch": q,
                "gsrlimit": str(limit),
                "prop": "imageinfo",
                "iiprop": "url|extmetadata",
                "format": "json",
            },
            headers={"User-Agent": "ChronoArchiveBot/1.0 (watch curation; +https://github.com/)"},
            timeout=15,
        )
        if r.ok:
            pages = (r.json().get("query") or {}).get("pages") or {}
            for page in pages.values():
                infos = page.get("imageinfo") or []
                if not infos:
                    continue
                u = infos[0].get("url", "")
                desc = clean_text(
                    ((infos[0].get("extmetadata") or {}).get("ImageDescription") or {}).get("value", "")
                )
                meta = f"{page.get('title', '')} {desc}".lower()
                if u and is_photo_url(u) and not any(t in meta for t in BAD_IMAGE_TERMS):
                    found.append({"url": u, "meta": meta, "is_hero": False})
    except Exception as exc:
        log.warning("Wikimedia exact watch search failed (%s): %s", q, exc)
    return found


def expand_same_watch_images(article, candidates, topic_query=""):
    """Collect extra candidate photos of the exact same watch across feeds & Wikimedia."""
    base_images = list(article.get("images") or [])
    seen = {im.get("url") for im in base_images if im.get("url")}
    watch_q = extract_exact_watch_query(article.get("title", ""), topic_query=topic_query)
    if not watch_q:
        return base_images

    q_tokens = [t for t in re.findall(r"[a-z0-9]{2,}", watch_q.lower())]
    if q_tokens:
        for cand in candidates[:25]:
            if cand.get("url") == article.get("url"):
                continue
            blob = f"{cand.get('title', '')} {cand.get('summary', '')}".lower()
            if all(tok in blob for tok in q_tokens[:2]):
                extra_art = scrape_article(cand)
                for im in extra_art.get("images", []):
                    u = im.get("url")
                    if u and u not in seen:
                        seen.add(u)
                        base_images.append(im)

    if len(base_images) < 8:
        for im in search_wikimedia_exact_watch(watch_q, limit=6):
            u = im.get("url")
            if u and u not in seen:
                seen.add(u)
                base_images.append(im)

    return base_images


def fallback_script(article, topic_query=""):
    title = article["title"]
    excerpt = clean_text(article["text"])[:650]
    if not excerpt:
        excerpt = title
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", excerpt) if len(s.strip()) > 20]
    scenes = []
    for idx in range(5):
        line = sentences[idx] if idx < len(sentences) else excerpt[:180]
        scenes.append({
            "voice": limit_scene(prep_spoken_text(line)),
            "view": "detail" if idx % 2 else "front",
            "photo_hint": title,
        })
    return {
        "title": title[:85],
        "caption": f"{title[:130]} #watches #horology #watchcollecting",
        "scenes": scenes,
    }


def generate_script(article, topic_query="", batch_idx=0):
    if not GEMINI_KEY:
        log.warning("GEMINI_KEY missing; using grounded fallback script.")
        return fallback_script(article, topic_query=topic_query)

    image_context = [
        clean_text(image.get("meta", ""))[:140]
        for image in article.get("images", [])[:10]
    ]
    focus_instruction = (
        f"USER TOPIC FOCUS: Emphasize '{topic_query}' where covered in the article.\n"
        if topic_query else ""
    )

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

    log.warning("All Gemini attempts failed; using fallback script.")
    return fallback_script(article, topic_query=topic_query)


def image_score(item, hint, title, view):
    meta = item.get("meta", "").lower()
    url = item.get("url", "").lower()
    combined_meta = f"{meta} {url}"
    stop = {
        "the", "and", "for", "with", "from", "watch", "watches",
        "hodinkee", "look", "this", "that", "photo", "story", "news",
    }
    title_tokens = set(re.findall(r"[a-z0-9]{3,}", title.lower())) - stop
    hint_tokens = set(re.findall(r"[a-z0-9]{3,}", hint.lower())) - stop
    meta_tokens = set(re.findall(r"[a-z0-9]{3,}", combined_meta))

    score = 0
    if item.get("is_hero") or "hero" in url:
        score += 12
    score += 8 * len(title_tokens & meta_tokens)
    score += 5 * len(hint_tokens & meta_tokens)

    view_terms = {
        "front": {"dial", "face", "front", "hands"},
        "back": {"back", "caseback", "movement", "calibre", "caliber", "rotor"},
        "detail": {"detail", "crown", "bezel", "dial", "hands", "finishing"},
        "wrist": {"wrist", "wearing", "on-wrist"},
        "people": {"watchmaker", "founder", "collector", "portrait", "interview"},
        "workshop": {"workshop", "bench", "maker", "tools", "assembly"},
    }
    score += 3 * len(view_terms.get(view, set()) & meta_tokens)

    # Penalize images whose URL/metadata explicitly names a conflicting watch brand/model
    subject_blob = f"{title} {hint}".lower()
    for brand in KNOWN_WATCH_BRANDS:
        if brand in combined_meta and brand not in subject_blob:
            score -= 150

    if any(term in meta for term in BAD_IMAGE_TERMS):
        score -= 100
    return score


def verify_image_with_gemini(img_path, article_title, voice_text, photo_hint, strict_hint=True):
    """Return True if the image matches the article subject (and optionally the scene hint)."""
    if not GEMINI_KEY:
        return True

    try:
        with Image.open(img_path) as im:
            preview = im.copy()
            preview.thumbnail((768, 768), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        preview.convert("RGB").save(buf, format="JPEG", quality=80)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")

        if strict_hint:
            requirement = (
                "Does this image show the ACTUAL watch/subject of the article AND reasonably fit "
                f"the scene/hint ('{photo_hint}') without showing a different watch brand or model?"
            )
        else:
            requirement = (
                "Does this image show the ACTUAL watch/subject of the article rather than a "
                "different watch brand/model (such as an unrelated brand in a multi-watch roundup) "
                "or an unrelated photo?"
            )

        prompt = (
            "You are verifying visual correspondence for a watch Reel.\n"
            f"Article title: {article_title}\n"
            f"Scene narration: {voice_text}\n"
            f"Scene visual hint: {photo_hint}\n\n"
            f"{requirement}\n"
            'Reply with JSON only: {"match": true/false, "reason": "short phrase"}'
        )

        for model in VISION_MODELS:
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

    return True


def is_usable_photo(image):
    width, height = image.size
    if width < 360 or height < 260:
        return False
    if width > height * 2.3 and height < 500:
        return False
    return True


def is_mostly_white_cutout(image):
    small = image.resize((64, 64), Image.Resampling.BILINEAR)
    get_flat = getattr(small, "get_flattened_data", None)
    pixels = list(get_flat() if callable(get_flat) else small.getdata())
    bright = sum(1 for r, g, b in pixels if r > 242 and g > 242 and b > 242)
    return (bright / max(1, len(pixels))) > 0.52


def make_backdrop(path, seed=0):
    palettes = [(13, 16, 22), (20, 17, 15), (12, 19, 24)]
    image = Image.new("RGB", (WIDTH, HEIGHT), palettes[seed % len(palettes)])
    draw = ImageDraw.Draw(image)
    draw.rectangle((76, 280, WIDTH - 76, HEIGHT - 280), outline=(49, 54, 64), width=2)
    draw.line((190, 1510, WIDTH - 190, 1510), fill=(184, 145, 75), width=3)
    image.save(path, "JPEG", quality=94)


VARIANT_ANCHORS = [(0.5, 0.5), (0.30, 0.35), (0.70, 0.65), (0.5, 0.28), (0.5, 0.72)]


def compose_photo(source, output, variant=0):
    """Full-bleed editorial frame. variant>0 re-crops the same photo into a new 'shot'."""
    source = ImageOps.exif_transpose(source).convert("RGB")
    if is_mostly_white_cutout(source):
        mx = int(source.width * 0.08)
        my = int(source.height * 0.08)
        if source.width - 2 * mx > 240 and source.height - 2 * my > 240:
            source = source.crop((mx, my, source.width - mx, source.height - my))

    if variant:
        ax, ay = VARIANT_ANCHORS[variant % len(VARIANT_ANCHORS)]
        cw, ch = int(source.width * 0.62), int(source.height * 0.62)
        if cw >= 480 and ch >= 340:
            x0 = int((source.width - cw) * ax)
            y0 = int((source.height - ch) * ay)
            source = source.crop((x0, y0, x0 + cw, y0 + ch))

    aspect = source.width / max(1, source.height)

    if aspect <= 0.8:
        canvas = ImageOps.fit(
            source, (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS, centering=(0.5, 0.4)
        )
    else:
        bg = ImageOps.fit(source, (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS)
        bg = bg.filter(ImageFilter.GaussianBlur(40))
        bg = Image.blend(bg, Image.new("RGB", (WIDTH, HEIGHT), (8, 10, 14)), 0.70)
        fh = int(round(min(1500, max(1000, WIDTH / aspect))))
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

    gh = 820
    grad = Image.new("L", (WIDTH, gh))
    gd = ImageDraw.Draw(grad)
    for yy in range(gh):
        gd.line([(0, yy), (WIDTH, yy)], fill=int(205 * (yy / gh) ** 1.6))
    canvas.paste(Image.new("RGB", (WIDTH, gh), (6, 8, 12)), (0, HEIGHT - gh), grad)

    th = 340
    tgrad = Image.new("L", (WIDTH, th))
    td = ImageDraw.Draw(tgrad)
    for yy in range(th):
        td.line([(0, yy), (WIDTH, yy)], fill=int(150 * (1 - yy / th) ** 1.5))
    canvas.paste(Image.new("RGB", (WIDTH, th), (6, 8, 12)), (0, 0), tgrad)

    canvas.save(output, "JPEG", quality=95)


def _open_bytes(raw):
    with Image.open(io.BytesIO(raw)) as image:
        image.load()
        return image.copy()


def download_scene_image(images, hint, title, view, voice_text, output, used_urls,
                         verified_cache, seed, use_counts=None):
    """Pick a vision-verified image of the exact watch/subject; prefer unused + matching hint.
    Reused photos get a different crop so each scene feels like a new shot."""
    if use_counts is None:
        use_counts = {}
    ranked = sorted(
        images,
        key=lambda item: image_score(item, hint, title, view),
        reverse=True,
    )
    pool = []

    for item in ranked[:12]:
        if image_score(item, hint, title, view) <= -100:
            continue
        url = item.get("url", "")
        if not url or not is_photo_url(url):
            continue
        if verified_cache.get(url) is False:
            continue
        try:
            response = SESSION.get(url, timeout=25)
            if not response.ok or len(response.content) < 12000:
                continue
            raw = response.content
            src = _open_bytes(raw)
            if not is_usable_photo(src):
                continue

            compose_photo(src, output, variant=use_counts.get(url, 0))

            if url not in used_urls and verify_image_with_gemini(
                output, title, voice_text, hint, strict_hint=True
            ):
                verified_cache[url] = True
                used_urls.add(url)
                use_counts[url] = use_counts.get(url, 0) + 1
                log.info("Selected scene image (exact match): %s", url)
                return

            is_subj = (
                verified_cache[url]
                if url in verified_cache
                else verify_image_with_gemini(
                    output, title, voice_text, hint, strict_hint=False
                )
            )
            verified_cache[url] = is_subj
            if is_subj:
                pool.append((url, raw))
        except Exception as exc:
            log.warning("Image candidate failed (%s): %s", url, exc)

    if pool:
        fresh = [p for p in pool if p[0] not in used_urls]
        url, raw = fresh[0] if fresh else min(pool, key=lambda p: use_counts.get(p[0], 0))
        compose_photo(_open_bytes(raw), output, variant=use_counts.get(url, 0))
        used_urls.add(url)
        use_counts[url] = use_counts.get(url, 0) + 1
        log.info("Selected verified article image (shot %d): %s", use_counts[url], url)
        return

    log.warning("No vision-verified watch photo for scene %s; using editorial backdrop.", seed)
    make_backdrop(output, seed)


def tts_mp3(text, output):
    """Neural voiceover via edge-tts with connection-drop retry and brief pacing."""
    spoken = prep_spoken_text(text)
    output.unlink(missing_ok=True)

    voices = []
    for voice in EDGE_VOICES:
        if voice and voice not in voices:
            voices.append(voice)

    for voice in voices:
        for attempt in range(3):
            try:
                cmd = ["edge-tts", "--voice", voice, "--text", spoken, "--write-media", str(output)]
                if TTS_RATE:
                    cmd.append(f"--rate={TTS_RATE}")
                if TTS_PITCH:
                    cmd.append(f"--pitch={TTS_PITCH}")
                run(cmd, timeout=90)
                if output.exists() and output.stat().st_size > 1000:
                    time.sleep(0.8)
                    return
            except Exception as exc:
                log.warning("edge-tts (%s) attempt %d failed: %s", voice, attempt + 1, exc)
                time.sleep(2.5 * (attempt + 1))

    run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
        "-t", "6", "-c:a", "libmp3lame", "-b:a", "128k", str(output),
    ], timeout=30)


def audio_duration(mp3):
    res = subprocess.run(
        ["ffmpeg", "-i", str(mp3)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=30,
    )
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", res.stderr)
    return max(2.0, int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))) if m else 8.0


def pick_local_music_track():
    if not MUSIC_DIR.exists():
        return None
    tracks = [
        p for p in MUSIC_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in {".mp3", ".wav", ".m4a", ".ogg", ".flac"}
    ]
    return random.choice(tracks) if tracks else None


def ass_time(sec):
    sec = max(0.0, float(sec))
    h, m, s = int(sec // 3600), int((sec % 3600) // 60), int(sec % 60)
    cs = int((sec - int(sec)) * 100)
    return f"{h}:{m:02}:{s:02}.{cs:02}"


def write_ass(text, dur, out_ass):
    words = text.split()
    chunks = [" ".join(words[i : i + 3]) for i in range(0, len(words), 3)] or [text]
    total_w = max(1, len(words))
    pos = 0
    events = []
    for ch in chunks:
        cnt = len(ch.split())
        t0, t1 = dur * (pos / total_w), dur * ((pos + cnt) / total_w)
        pos += cnt
        safe = ch.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
        events.append(f"Dialogue: 0,{ass_time(t0)},{ass_time(t1)},Caption,,0,0,0,,{safe}")
    header = (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1080\nPlayResY: 1920\nWrapStyle: 2\n"
        "[V4+ Styles]\nFormat: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
        "Style: Caption,DejaVu Sans,56,&H00FFFFFF,&H0000FFFF,&H00101010,&H99000000,1,0,0,0,100,100,0,0,1,4,2,2,110,110,430,1\n"
        "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
    )
    out_ass.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def render_scene_clip(jpg_path, mp3_path, ass_path, dur, out_mp4, idx, music_track=None):
    total_frames = max(1, int(round(dur * FPS)))
    denom = max(1, total_frames - 1)

    if idx % 2 == 1:
        zoom_expr = f"1.0+0.045*(1-cos(PI*on/{denom}))/2"
    else:
        zoom_expr = f"1.045-0.045*(1-cos(PI*on/{denom}))/2"

    x_expr = "(iw-iw/zoom)/2"
    y_expr = "(ih-ih/zoom)/2"

    vf = (
        f"scale=4320:-2:flags=lanczos,"
        f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':d={total_frames}:s={WIDTH}x{HEIGHT}:fps={FPS},"
        f"subtitles={ass_path.as_posix()},format=yuv420p,setsar=1"
    )

    fade_out_st = max(0.0, dur - 0.9)
    gain = max(0.05, min(0.65, MUSIC_GAIN))

    if music_track:
        inputs = ["-loop", "1", "-i", str(jpg_path), "-i", str(mp3_path), "-stream_loop", "-1", "-i", str(music_track)]
        music_filter = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=1.08[voice];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"atrim=0:{dur:.3f},asetpts=PTS-STARTPTS,afade=t=in:st=0:d=0.7,afade=t=out:st={fade_out_st:.3f}:d=0.9[music];"
            f"[voice][music]amix=inputs=2:duration=first:weights=1.0 {gain:.3f}:normalize=0,{LOUDNORM}[aout]"
        )
    else:
        inputs = ["-loop", "1", "-i", str(jpg_path), "-i", str(mp3_path)]
        chord_expr = (
            "(0.036*sin(2*PI*110*t)*(0.85+0.15*sin(2*PI*0.18*t))"
            "+0.028*sin(2*PI*164.81*t)*(0.85+0.15*cos(2*PI*0.13*t))"
            "+0.022*sin(2*PI*246.94*t)*(0.85+0.15*sin(2*PI*0.21*t))"
            "+0.015*sin(2*PI*329.63*t))"
        )
        music_filter = (
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=1.08[voice];"
            f"aevalsrc='{chord_expr}':s=44100:c=stereo:d={dur:.3f},"
            f"lowpass=f=480,afade=t=in:st=0:d=0.7,afade=t=out:st={fade_out_st:.3f}:d=0.9[music];"
            f"[voice][music]amix=inputs=2:duration=first:weights=1.0 {gain:.3f}:normalize=0,{LOUDNORM}[aout]"
        )

    run([
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", f"{vf}[vout];{music_filter}",
        "-map", "[vout]",
        "-map", "[aout]",
        "-t", f"{dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-shortest", str(out_mp4),
    ], timeout=240)


def concat_clips_with_xfade(clips, durations, out_mp4):
    if len(clips) == 1:
        run([
            "ffmpeg", "-y", "-i", str(clips[0]),
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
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
        tr = transitions[(i - 1) % len(transitions)]
        parts.append(
            f"{v_prev}[{i}:v]xfade=transition={tr}:duration={d:.3f}:offset={offset:.3f},format=yuv420p{v_next}"
        )
        parts.append(f"{a_prev}[{i}:a]acrossfade=d={d:.3f}:c1=tri:c2=tri{a_next}")
        v_prev = v_next
        a_prev = a_next
        elapsed = offset + durations[i]

    run([
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", ";".join(parts),
        "-map", v_prev,
        "-map", a_prev,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart",
        str(out_mp4),
    ], timeout=240)


# --- GRID MODE (3x2 numbered 1-6 watch grid, 1080x1350) ---

GRID_THEMES = [
    (
        "6 Shades of Blue",
        [(25, 48, 82), (34, 65, 108), (19, 38, 66), (44, 78, 124), (21, 42, 72), (30, 57, 94)],
    ),
    (
        "6 Iconic Chronographs",
        [(22, 25, 31), (28, 32, 40), (18, 21, 27), (32, 36, 44), (20, 23, 29), (26, 30, 38)],
    ),
    (
        "6 Dress & Sector Dials",
        [(24, 22, 20), (31, 28, 25), (19, 17, 16), (35, 31, 28), (22, 20, 18), (28, 25, 22)],
    ),
    (
        "6 Cult Dive Watches",
        [(14, 34, 44), (19, 44, 56), (12, 28, 37), (23, 52, 66), (16, 38, 49), (21, 47, 60)],
    ),
]


def generate_grid_plan(articles, topic_query="", batch_idx=0):
    summaries = [
        {
            "title": a.get("title", ""),
            "images": [clean_text(im.get("meta", ""))[:100] for im in a.get("images", [])[:4]],
        }
        for a in articles[:10]
    ]
    theme_fallback_title, palette = GRID_THEMES[batch_idx % len(GRID_THEMES)]
    default_slots = [
        {
            "slot": i + 1,
            "brand": f"WATCH {i + 1}",
            "model": summaries[i % len(summaries)]["title"][:36] if summaries else "Horology Pick",
        }
        for i in range(6)
    ]
    default_plan = {
        "headline": topic_query.title() if topic_query else theme_fallback_title,
        "caption": (
            f"{topic_query.title() if topic_query else theme_fallback_title} — "
            "6 standout pieces. #watches #watchcollecting #watchnerd"
        ),
        "slots": default_slots,
    }
    if not GEMINI_KEY:
        return default_plan, palette

    prompt = f"""Create a 6-watch grid curation from these watch articles/topics.
Topic focus: {topic_query or 'curated watch lineup'}.
Return ONLY valid JSON with:
- "headline": short punchy grid title (e.g. "6 Shades of Blue" or "6 Standout Chronographs")
- "caption": engaging Instagram caption + 3-4 watch hashtags
- "slots": array of 6 items, each with "slot" (1..6), "brand" (ALL CAPS brand name, 1-3 words), and "model" (short model name).
Stay grounded in the provided articles/topic.

ARTICLES:
{json.dumps(summaries)}"""

    for model in MODELS:
        try:
            r = SESSION.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": GEMINI_KEY},
                json={
                    "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.7},
                },
                timeout=30,
            )
            if not r.ok:
                continue
            parts = r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
            raw = "".join(p.get("text", "") for p in parts).strip()
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
            start, end = raw.find("{"), raw.rfind("}")
            if start != -1 and end != -1:
                data = json.loads(raw[start:end + 1])
                slots = data.get("slots") or []
                if len(slots) == 6:
                    cleaned_slots = []
                    for idx, s in enumerate(slots, 1):
                        cleaned_slots.append({
                            "slot": idx,
                            "brand": clean_text(s.get("brand") or f"WATCH {idx}").upper()[:24],
                            "model": clean_text(s.get("model") or "")[:40],
                        })
                    return {
                        "headline": clean_text(data.get("headline")) or default_plan["headline"],
                        "caption": clean_text(data.get("caption")) or default_plan["caption"],
                        "slots": cleaned_slots,
                    }, palette
        except Exception as exc:
            log.warning("Grid plan failed (%s): %s", model, exc)

    return default_plan, palette


def pick_grid_cell_image(articles, slot, used_urls, verified_cache, tmp_path):
    brand_q = f"{slot.get('brand', '')} {slot.get('model', '')}".strip()
    ranked_articles = sorted(
        articles,
        key=lambda a: image_score(
            {"meta": f"{a.get('title', '')} {a.get('text', '')[:300]}", "url": a.get("url", ""), "is_hero": True},
            brand_q,
            brand_q,
            "front",
        ),
        reverse=True,
    )

    candidate_imgs = []
    for art in ranked_articles:
        for im in art.get("images", []):
            candidate_imgs.append((im, art.get("title", "")))

    candidate_imgs.sort(
        key=lambda pair: image_score(pair[0], brand_q, pair[1], "front"),
        reverse=True,
    )

    for im, art_title in candidate_imgs[:14]:
        if image_score(im, brand_q, art_title, "front") <= -100:
            continue
        url = im.get("url", "")
        if not url or not is_photo_url(url) or url in used_urls:
            continue
        if verified_cache.get(url) is False:
            continue
        try:
            resp = SESSION.get(url, timeout=20)
            if not resp.ok or len(resp.content) < 12000:
                continue
            src = _open_bytes(resp.content)
            if not is_usable_photo(src):
                continue
            src.convert("RGB").save(tmp_path, "JPEG", quality=90)
            ok = (
                True
                if verified_cache.get(url) is True
                else verify_image_with_gemini(
                    tmp_path,
                    art_title,
                    f"Slot {slot['slot']}: {slot['brand']} {slot['model']}",
                    f"{slot['brand']} {slot['model']} watch",
                    strict_hint=False,
                )
            )
            verified_cache[url] = ok
            if ok:
                used_urls.add(url)
                return _open_bytes(resp.content)
        except Exception as exc:
            log.warning("Grid image failed (%s): %s", url, exc)

    if brand_q:
        for im in search_wikimedia_exact_watch(brand_q, limit=4):
            url = im.get("url", "")
            if not url or url in used_urls or verified_cache.get(url) is False:
                continue
            try:
                resp = SESSION.get(url, timeout=20)
                if not resp.ok or len(resp.content) < 12000:
                    continue
                src = _open_bytes(resp.content)
                if not is_usable_photo(src):
                    continue
                src.convert("RGB").save(tmp_path, "JPEG", quality=90)
                if verify_image_with_gemini(
                    tmp_path,
                    brand_q,
                    f"Slot {slot['slot']}: {brand_q}",
                    f"{brand_q} watch",
                    strict_hint=True,
                ):
                    verified_cache[url] = True
                    used_urls.add(url)
                    return _open_bytes(resp.content)
                verified_cache[url] = False
            except Exception:
                continue

    return None


def render_grid_image(slots, palette, articles, out_jpg, tmp_dir, used_urls, verified_cache):
    canvas = Image.new("RGB", (GRID_W, GRID_H), (12, 15, 20))
    draw = ImageDraw.Draw(canvas)

    cols, rows = 3, 2
    cell_w = GRID_W // cols
    cell_h = GRID_H // rows

    font_brand = load_font(22, bold=True)
    font_model = load_font(16, bold=False)
    font_num = load_font(42, bold=True)

    for idx in range(6):
        r_idx = idx // cols
        c_idx = idx % cols
        x0 = c_idx * cell_w
        y0 = r_idx * cell_h
        x1 = x0 + cell_w
        y1 = y0 + cell_h

        bg_col = palette[idx % len(palette)]
        draw.rectangle((x0, y0, x1, y1), fill=bg_col)

        slot = slots[idx]
        tmp_img = tmp_dir / f"grid_cell_{idx + 1}.jpg"
        watch_img = pick_grid_cell_image(articles, slot, used_urls, verified_cache, tmp_img)
        tmp_img.unlink(missing_ok=True)

        if watch_img is not None:
            w_img = ImageOps.exif_transpose(watch_img).convert("RGB")
            if is_mostly_white_cutout(w_img):
                mx = int(w_img.width * 0.08)
                my = int(w_img.height * 0.08)
                if w_img.width - 2 * mx > 180 and w_img.height - 2 * my > 180:
                    w_img = w_img.crop((mx, my, w_img.width - mx, w_img.height - my))
            max_w = cell_w - 64
            max_h = cell_h - 190
            scale = min(max_w / max(1, w_img.width), max_h / max(1, w_img.height))
            nw = max(1, int(round(w_img.width * scale)))
            nh = max(1, int(round(w_img.height * scale)))
            resized = w_img.resize((nw, nh), Image.Resampling.LANCZOS)
            px = x0 + (cell_w - nw) // 2
            py = y0 + 82 + (max_h - nh) // 2
            canvas.paste(resized, (px, py))

        brand_txt = clean_text(slot.get("brand") or f"WATCH {idx + 1}").upper()
        bbox_b = draw.textbbox((0, 0), brand_txt, font=font_brand)
        bw = bbox_b[2] - bbox_b[0]
        draw.text(
            (x0 + (cell_w - bw) // 2, y0 + 24),
            brand_txt,
            fill=(245, 247, 250),
            font=font_brand,
        )

        model_txt = clean_text(slot.get("model") or "")
        if model_txt:
            bbox_m = draw.textbbox((0, 0), model_txt, font=font_model)
            mw = bbox_m[2] - bbox_m[0]
            if mw <= cell_w - 24:
                draw.text(
                    (x0 + (cell_w - mw) // 2, y0 + 52),
                    model_txt,
                    fill=(205, 214, 226),
                    font=font_model,
                )

        num_txt = str(idx + 1)
        bbox_n = draw.textbbox((0, 0), num_txt, font=font_num)
        nw_txt = bbox_n[2] - bbox_n[0]
        draw.text(
            (x0 + (cell_w - nw_txt) // 2, y1 - 66),
            num_txt,
            fill=(255, 255, 255),
            font=font_num,
        )

        if c_idx > 0:
            draw.line([(x0, y0), (x0, y1)], fill=(255, 255, 255), width=2)
        if r_idx > 0:
            draw.line([(x0, y0), (x1, y0)], fill=(255, 255, 255), width=2)

    canvas.save(out_jpg, "JPEG", quality=95)


# --- PUBLISHING ---

def upload_release_asset(file_path):
    if not (GH_TOKEN and REPO):
        return ""
    run([
        "gh", "release", "upload", "latest-reel", str(file_path),
        "--repo", REPO, "--clobber",
    ], timeout=120)
    return f"https://github.com/{REPO}/releases/download/latest-reel/{file_path.name}"


def publish_reel_to_instagram(video_url, caption):
    if not (PUBLISH and IG_USER_ID and IG_ACCESS_TOKEN and video_url):
        log.info("Instagram Reel publishing skipped.")
        return

    create_r = SESSION.post(
        f"{GRAPH_API_BASE}/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption[:2200],
            "share_to_feed": "true",
            "access_token": IG_ACCESS_TOKEN,
        },
        timeout=30,
    )
    if not create_r.ok:
        raise RuntimeError(f"Instagram container creation failed ({create_r.status_code}): {create_r.text}")

    creation_id = create_r.json().get("id")
    if not creation_id:
        raise RuntimeError(f"Instagram container creation returned no id: {create_r.text}")

    for _ in range(36):
        time.sleep(10)
        status_r = SESSION.get(
            f"{GRAPH_API_BASE}/{creation_id}",
            params={"fields": "status_code", "access_token": IG_ACCESS_TOKEN},
            timeout=20,
        )
        if not status_r.ok:
            raise RuntimeError(f"Instagram container status failed ({status_r.status_code}): {status_r.text}")
        code = status_r.json().get("status_code")
        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError(f"Instagram Reel container error: {status_r.text}")
    else:
        raise RuntimeError("Instagram Reel container timed out waiting for FINISHED")

    pub_r = SESSION.post(
        f"{GRAPH_API_BASE}/{IG_USER_ID}/media_publish",
        data={"creation_id": creation_id, "access_token": IG_ACCESS_TOKEN},
        timeout=30,
    )
    if not pub_r.ok:
        raise RuntimeError(f"Instagram media_publish failed ({pub_r.status_code}): {pub_r.text}")
    log.info("PUBLISHED TO INSTAGRAM REELS: %s", pub_r.json())


def publish_image_to_instagram(image_url, caption):
    if not (PUBLISH and IG_USER_ID and IG_ACCESS_TOKEN and image_url):
        log.info("Instagram image publishing skipped.")
        return

    create_r = SESSION.post(
        f"{GRAPH_API_BASE}/{IG_USER_ID}/media",
        data={
            "image_url": image_url,
            "caption": caption[:2200],
            "access_token": IG_ACCESS_TOKEN,
        },
        timeout=30,
    )
    if not create_r.ok:
        raise RuntimeError(f"Instagram image container failed ({create_r.status_code}): {create_r.text}")

    creation_id = create_r.json().get("id")
    if not creation_id:
        raise RuntimeError(f"Instagram image container returned no id: {create_r.text}")

    for _ in range(12):
        time.sleep(4)
        status_r = SESSION.get(
            f"{GRAPH_API_BASE}/{creation_id}",
            params={"fields": "status_code", "access_token": IG_ACCESS_TOKEN},
            timeout=20,
        )
        if status_r.ok:
            code = status_r.json().get("status_code")
            if code == "FINISHED":
                break
            if code == "ERROR":
                raise RuntimeError(f"Instagram image container error: {status_r.text}")

    pub_r = SESSION.post(
        f"{GRAPH_API_BASE}/{IG_USER_ID}/media_publish",
        data={"creation_id": creation_id, "access_token": IG_ACCESS_TOKEN},
        timeout=30,
    )
    if not pub_r.ok:
        raise RuntimeError(f"Instagram image media_publish failed ({pub_r.status_code}): {pub_r.text}")
    log.info("PUBLISHED GRID TO INSTAGRAM: %s", pub_r.json())


# --- ORCHESTRATION ---

def build_single_reel(candidates, picked_urls, batch_idx, total_reels):
    chosen = choose_article(candidates, picked_urls, topic_query=TOPIC_QUERY)
    article = scrape_article(chosen)
    if article.get("url") or article.get("title") or TOPIC_QUERY:
        if article.get("url"):
            picked_urls.add(article["url"])
        save_used(article.get("url", ""), title=article.get("title", ""), topic_query=TOPIC_QUERY)

    scene_images = expand_same_watch_images(article, candidates, topic_query=TOPIC_QUERY)
    script = generate_script(article, topic_query=TOPIC_QUERY, batch_idx=batch_idx)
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
        dur = audio_duration(mp3)
        download_scene_image(
            scene_images,
            photo_hint,
            article.get("title") or "",
            view_pref,
            voice_text,
            jpg,
            used_urls,
            verified_cache,
            seed=idx + batch_idx,
            use_counts=use_counts,
        )
        write_ass(voice_text, dur, ass)
        render_scene_clip(jpg, mp3, ass, dur, out_mp4, idx, music_track=music_track)
        scene_mp4s.append(out_mp4)
        scene_durs.append(dur)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out_name = f"{stamp}-b{batch_idx + 1}-hodinkee-reel.mp4"
    final_mp4 = REELS / out_name
    concat_clips_with_xfade(scene_mp4s, scene_durs, final_mp4)

    caption = str(script.get("caption") or "").strip()
    (REELS / out_name.replace(".mp4", ".json")).write_text(
        json.dumps(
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
        encoding="utf-8",
    )

    hosted_url = upload_release_asset(final_mp4) or (
        f"{PUBLIC_REEL_BASE_URL}/{out_name}" if PUBLIC_REEL_BASE_URL else ""
    )
    publish_reel_to_instagram(hosted_url, caption)
    log.info("DONE REEL (%d/%d): %s", batch_idx + 1, total_reels, final_mp4)


def build_single_grid(candidates, scraped_pool, picked_urls, batch_idx, total_posts):
    while len(scraped_pool) < min(12, len(candidates)):
        chosen = choose_article(candidates, picked_urls, topic_query=TOPIC_QUERY)
        if chosen.get("url") in picked_urls:
            break
        picked_urls.add(chosen["url"])
        scraped_pool.append(scrape_article(chosen))

    plan, palette = generate_grid_plan(scraped_pool, topic_query=TOPIC_QUERY, batch_idx=batch_idx)

    run_id = hashlib.sha256(
        f"grid-{datetime.now(timezone.utc).isoformat()}-{batch_idx}".encode()
    ).hexdigest()[:10]
    grid_work = WORK / run_id
    grid_work.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    out_name = f"{stamp}-b{batch_idx + 1}-hodinkee-grid.jpg"
    final_jpg = REELS / out_name

    used_urls = set()
    verified_cache = {}
    render_grid_image(
        plan["slots"],
        palette,
        scraped_pool,
        final_jpg,
        grid_work,
        used_urls,
        verified_cache,
    )

    caption = str(plan.get("caption") or "").strip()
    (REELS / out_name.replace(".jpg", ".json")).write_text(
        json.dumps(
            {
                "mode": "grid",
                "batch_index": batch_idx + 1,
                "batch_total": total_posts,
                "topic_query": TOPIC_QUERY,
                "headline": plan.get("headline"),
                "caption": caption,
                "slots": plan.get("slots"),
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    hosted_url = upload_release_asset(final_jpg) or (
        f"{PUBLIC_REEL_BASE_URL}/{out_name}" if PUBLIC_REEL_BASE_URL else ""
    )
    publish_image_to_instagram(hosted_url, caption)
    log.info("DONE GRID (%d/%d): %s", batch_idx + 1, total_posts, final_jpg)


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    REELS.mkdir(parents=True, exist_ok=True)

    candidates = fetch_candidates()
    picked_urls = set()
    scraped_pool = []

    for i in range(REEL_COUNT):
        if CONTENT_MODE == "grid":
            log.info("Generating Grid %d of %d (topic=%r)...", i + 1, REEL_COUNT, TOPIC_QUERY)
            build_single_grid(candidates, scraped_pool, picked_urls, batch_idx=i, total_posts=REEL_COUNT)
        else:
            log.info("Generating Reel %d of %d (topic=%r)...", i + 1, REEL_COUNT, TOPIC_QUERY)
            build_single_reel(candidates, picked_urls, batch_idx=i, total_reels=REEL_COUNT)

        if i + 1 < REEL_COUNT and PUBLISH and IG_USER_ID and IG_ACCESS_TOKEN:
            time.sleep(5)


if __name__ == "__main__":
    main()
