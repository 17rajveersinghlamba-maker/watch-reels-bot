#!/usr/bin/env python3
"""THE CHRONO ARCHIVE — Research-first watch Reel generator."""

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

PUBLIC_REEL_BASE_URL = os.getenv(
    "PUBLIC_REEL_BASE_URL", ""
).strip().rstrip("/")

GH_TOKEN = os.getenv("GH_TOKEN", "").strip()
REPO = os.getenv("REPO", "").strip()

WIDTH, HEIGHT, FPS = 1080, 1920, 30
XFADE_SEC = 0.25
LOUDNORM = "loudnorm=I=-14:TP=-1.5:LRA=11"

MAX_ARTICLE_TEXT = 18000
MAX_IMAGES_PER_SCENE = 50
MAX_JUDGED_PER_SCENE = 25
VISION_MIN_SCORE = 72

BAD_IMAGE_TERMS = (
    "logo", "avatar", "icon", "sprite", "author", "badge",
    "collage", "comparison", "banner", "header", "sponsor",
    "promo", "newsletter", "shop-banner", "related",
    "sidebar", "placeholder",
)

SKIP_STORY_TERMS = (
    "podcast", "business-of-watches", "business of watches",
    "talking watches", "newsletter", "gift-guide", "gift guide",
    "giveaway", "sweepstakes", "hodinkee-radio",
)

NON_RASTER_EXTS = (
    ".pdf", ".djvu", ".tif", ".tiff", ".svg", ".webm",
    ".ogg", ".mp3", ".mp4", ".wav", ".flac", ".avi", ".mov",
)

# Promotional content that should never become Reel narration.
AD_TERMS = (
    "insurtech",
    "insurance platform",
    "insurance coverage",
    "protect the watches",
    "protect your watches",
    "watches and jewelry you love",
    "tokio marine",
    "axa xl",
    "safeguarded",
    "rest assured",
    "get a quote",
    "learn more",
    "sign up today",
    "subscribe now",
    "sponsored content",
    "advertisement",
    "paid partnership",
    "promotional offer",
    "shop now",
    "buy now",
)

# Common promotional/ad container identifiers.
AD_CONTAINER_TERMS = (
    "advert",
    "advertisement",
    "sponsor",
    "sponsored",
    "promotion",
    "promo",
    "newsletter",
    "subscribe",
    "marketing",
    "campaign",
    "partner-content",
    "paid-content",
    "ad-container",
    "ad-slot",
    "outbrain",
    "taboola",
)

GEMINI_DISABLED_FOR_RUN = False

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
            f"Command failed ({result.returncode}): "
            f"{' '.join(map(str, cmd))}\n{result.stderr[-2500:]}"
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
    return not any(path.endswith(ext) for ext in NON_RASTER_EXTS)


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
    match = re.match(r"^(.*[.!?])\s", cut + " ")

    if match and len(match.group(1).split()) >= 8:
        return match.group(1)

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


def is_advertising_text(text):
    normalized = clean_text(text).lower()

    if not normalized:
        return True

    if any(term in normalized for term in AD_TERMS):
        return True

    # Reject obvious generic marketing copy without rejecting
    # ordinary watch descriptions or auction information.
    marketing_patterns = (
        r"\bbacked by\b.{0,100}\b(insurance|insurtech|marine|axa)\b",
        r"\bno matter where your adventures take you\b",
        r"\bprotect.{0,50}(jewelry|jewellery|watches)\b",
        r"\bclick here to\b",
        r"\bdownload our app\b",
        r"\bjoin our mailing list\b",
    )

    return any(
        re.search(pattern, normalized)
        for pattern in marketing_patterns
    )


def clean_article_text(text):
    """Remove obvious advertising while preserving article paragraphs."""
    paragraphs = []

    for paragraph in str(text or "").splitlines():
        paragraph = clean_text(paragraph)

        if len(paragraph) < 35:
            continue

        if is_advertising_text(paragraph):
            continue

        paragraphs.append(paragraph)

    return "\n\n".join(paragraphs)[:MAX_ARTICLE_TEXT]


# ============================================================
# GEMINI
# ============================================================

def gemini_json(prompt, temperature=0.35, timeout=45, images=None):
    """Gemini JSON helper with fast quota handling."""
    global GEMINI_DISABLED_FOR_RUN

    if not GEMINI_KEY or GEMINI_DISABLED_FOR_RUN:
        return None

    parts = [{"text": prompt}]

    if images:
        for image in images:
            buf = io.BytesIO()
            image.convert("RGB").save(
                buf, format="JPEG", quality=85
            )

            parts.append({
                "inline_data": {
                    "mime_type": "image/jpeg",
                    "data": base64.b64encode(
                        buf.getvalue()
                    ).decode("ascii"),
                }
            })

    for model in MODELS:
        for attempt in range(2):
            try:
                response = SESSION.post(
                    (
                        "https://generativelanguage.googleapis.com/"
                        f"v1beta/models/{model}:generateContent"
                    ),
                    params={"key": GEMINI_KEY},
                    json={
                        "contents": [{
                            "role": "user",
                            "parts": parts,
                        }],
                        "generationConfig": {
                            "responseMimeType": "application/json",
                            "temperature": temperature,
                        },
                    },
                    timeout=timeout,
                )

                if response.status_code == 404:
                    log.warning(
                        "Gemini model unavailable: %s", model
                    )
                    break

                if response.status_code == 429:
                    log.error(
                        "Gemini quota/rate limit reached: %s",
                        response.text[:500],
                    )
                    GEMINI_DISABLED_FOR_RUN = True
                    return None

                if response.status_code in (500, 502, 503, 504):
                    log.warning(
                        "Gemini server error %s on %s",
                        response.status_code,
                        model,
                    )

                    if attempt == 0:
                        time.sleep(2)

                    continue

                if not response.ok:
                    log.error(
                        "Gemini API error %s on %s: %s",
                        response.status_code,
                        model,
                        response.text[:600],
                    )
                    break

                result_parts = (
                    response.json()
                    .get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [])
                )

                raw = "".join(
                    part.get("text", "")
                    for part in result_parts
                ).strip()

                raw = re.sub(
                    r"^```(?:json)?\s*|\s*```$",
                    "",
                    raw,
                    flags=re.I,
                )

                start = raw.find("{")
                end = raw.rfind("}")

                if start < 0 or end < 0:
                    log.warning(
                        "Gemini returned no JSON for %s", model
                    )
                    break

                try:
                    return json.loads(raw[start:end + 1])
                except json.JSONDecodeError as exc:
                    log.warning(
                        "Invalid Gemini JSON from %s: %s",
                        model,
                        exc,
                    )
                    break

            except requests.exceptions.Timeout:
                log.warning(
                    "Gemini timeout: %s attempt %d",
                    model,
                    attempt + 1,
                )

            except Exception as exc:
                log.warning(
                    "Gemini request failed (%s): %s",
                    model,
                    exc,
                )

            if attempt == 0:
                time.sleep(1)

    return None


# ============================================================
# ARTICLE SCRAPER
# ============================================================

class ArticleParser(HTMLParser):
    SKIP = {
        "script", "style", "noscript", "svg",
        "nav", "footer", "aside",
    }

    RELATED = {
        "related", "recommended", "trending",
        "sidebar", "more-from", "most-popular",
    }

    VOID_TAGS = {
        "area", "base", "br", "col", "embed", "hr",
        "img", "input", "link", "meta", "param",
        "source", "track", "wbr",
    }

    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)

        self.base_url = base_url
        self.skip_stack = []
        self.block_stack = []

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

        return (
            any(term in blob for term in self.RELATED)
            or any(term in blob for term in AD_CONTAINER_TERMS)
        )

    def blocked(self):
        return bool(self.skip_stack or self.block_stack)

    def add_image(self, raw_url, context="", hero=False):
        if not raw_url or self.blocked():
            return

        raw_url = raw_url.strip()

        if raw_url.startswith(("data:", "blob:")):
            return

        url = urljoin(self.base_url, raw_url)

        if (
            urlparse(url).scheme not in ("http", "https")
            or not is_photo_url(url)
        ):
            return

        if any(term in url.lower() for term in BAD_IMAGE_TERMS):
            return

        if url not in self.seen_images:
            self.seen_images.add(url)

            self.images.append({
                "url": url,
                "meta": clean_text(
                    context + " " + url
                ).lower(),
                "is_hero": hero,
            })

    def handle_starttag(self, tag, raw_attrs):
        tag = tag.lower()
        attrs = dict(raw_attrs)

        # Maintain nested excluded containers correctly.
        if self.skip_stack:
            if tag not in self.VOID_TAGS:
                self.skip_stack.append(tag)
            return

        if tag in self.SKIP:
            self.skip_stack.append(tag)
            return

        if self.block_stack:
            if tag not in self.VOID_TAGS:
                self.block_stack.append(tag)
            return

        if self.related_attrs(attrs):
            if tag not in self.VOID_TAGS:
                self.block_stack.append(tag)
            return

        if tag == "h1":
            self.in_h1 = True
            self.heading = []

        elif tag == "p":
            self.in_p = True
            self.paragraph = []

        elif tag == "meta":
            prop = (
                attrs.get("property")
                or attrs.get("name")
                or ""
            ).lower()

            if prop in (
                "og:image",
                "twitter:image",
                "twitter:image:src",
            ):
                self.add_image(
                    attrs.get("content"),
                    attrs.get("alt", ""),
                    True,
                )

            if prop in (
                "og:title",
                "twitter:title",
            ) and not self.title:
                self.title = clean_text(
                    attrs.get("content")
                )

        elif tag == "img":
            recent = (
                self.paragraphs[-1][-250:]
                if self.paragraphs else ""
            )

            context = " ".join([
                attrs.get("alt", ""),
                attrs.get("title", ""),
                attrs.get("class", ""),
                recent,
            ])

            chosen = ""

            for key in (
                "src",
                "data-src",
                "data-lazy-src",
                "data-original",
            ):
                if attrs.get(key):
                    chosen = attrs[key]
                    break

            srcset = (
                attrs.get("srcset")
                or attrs.get("data-srcset")
            )

            if srcset:
                choices = [
                    item.strip().split()[0]
                    for item in srcset.split(",")
                    if item.strip()
                ]

                if choices:
                    chosen = choices[-1]

            if chosen:
                self.add_image(
                    chosen,
                    context,
                    hero=("hero" in context.lower()),
                )

        elif tag == "a":
            href = attrs.get("href", "").strip()

            if href:
                full = urljoin(self.base_url, href)

                if (
                    "hodinkee.com"
                    in urlparse(full).netloc.lower()
                    and re.search(
                        r"/20\d{2}/\d{1,2}/\d{1,2}/",
                        full,
                    )
                    and full not in self.links
                ):
                    self.links.append(full)

    def handle_endtag(self, tag):
        tag = tag.lower()

        if self.skip_stack:
            if tag in self.skip_stack:
                index = len(self.skip_stack) - 1 - (
                    self.skip_stack[::-1].index(tag)
                )
                self.skip_stack = self.skip_stack[:index]
            return

        if self.block_stack:
            if tag in self.block_stack:
                index = len(self.block_stack) - 1 - (
                    self.block_stack[::-1].index(tag)
                )
                self.block_stack = self.block_stack[:index]
            return

        if tag == "h1" and self.in_h1:
            self.in_h1 = False
            self.title = (
                clean_text("".join(self.heading))
                or self.title
            )

        elif tag == "p" and self.in_p:
            self.in_p = False
            paragraph = clean_text(
                "".join(self.paragraph)
            )

            if (
                len(paragraph) >= 35
                and not is_advertising_text(paragraph)
            ):
                self.paragraphs.append(paragraph)

    def handle_data(self, data):
        if self.blocked():
            return

        if self.in_h1:
            self.heading.append(data)

        if self.in_p:
            self.paragraph.append(data)


def load_used():
    try:
        data = json.loads(
            USED_FILE.read_text(encoding="utf-8")
        )

        return set(data) if isinstance(data, list) else set()

    except Exception:
        return set()


def save_used(url):
    if not url:
        return

    REELS.mkdir(parents=True, exist_ok=True)

    used = load_used()
    used.add(url)

    USED_FILE.write_text(
        json.dumps(sorted(used)[-300:], indent=2),
        encoding="utf-8",
    )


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
                title = clean_text(
                    item.findtext("title")
                )

                link = (
                    item.findtext("link") or ""
                ).strip()

                description = clean_text(
                    item.findtext("description")
                )

                if link and link not in seen:
                    seen.add(link)

                    candidates.append({
                        "title": title or "Watch story",
                        "url": link,
                        "summary": description[:2000],
                    })

            if candidates:
                break

        except Exception as exc:
            log.warning("RSS error: %s", exc)

    try:
        response = SESSION.get(
            "https://www.hodinkee.com/latest",
            timeout=25,
        )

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
        candidate
        for candidate in candidates
        if not any(
            term in (
                f"{candidate.get('title', '')} "
                f"{candidate.get('url', '')}"
            ).lower()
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

        body = clean_article_text(
            "\n\n".join(parser.paragraphs)
        )

        if len(body) < 200:
            log.warning(
                "Article body extraction was short; "
                "using cleaned RSS summary if available."
            )

            summary = clean_article_text(
                candidate.get("summary", "")
            )

            if len(summary) > len(body):
                body = summary

        return {
            "title": (
                parser.title
                or candidate.get("title")
                or "Watch story"
            ),
            "url": response.url,
            "text": body[:MAX_ARTICLE_TEXT],
            "images": parser.images[:60],
        }

    except Exception as exc:
        log.warning(
            "Article scrape failed (%s): %s",
            url,
            exc,
        )

        return {
            "title": candidate.get("title") or "Watch story",
            "url": url,
            "text": clean_article_text(
                candidate.get("summary", "")
            ),
            "images": [],
        }


# ============================================================
# DETERMINISTIC ARTICLE RESEARCH
# ============================================================

WATCH_BRANDS = (
    "Rolex", "Patek Philippe", "Audemars Piguet",
    "Vacheron Constantin", "Omega", "Cartier",
    "Tudor", "Seiko", "Grand Seiko", "Citizen",
    "Casio", "Longines", "IWC", "Breitling",
    "Jaeger-LeCoultre", "Blancpain", "Breguet",
    "Zenith", "TAG Heuer", "Heuer", "Panerai",
    "Richard Mille", "F.P. Journe", "A. Lange & Söhne",
    "Hublot", "Chopard", "Piaget", "Girard-Perregaux",
    "Universal Genève", "Universal Geneve",
    "Hamilton", "Bulova", "Timex", "Doxa",
)


def deterministic_research(article):
    """Extract conservative facts without inventing watch specifications."""
    text = clean_article_text(article.get("text", ""))
    title = clean_text(article.get("title", ""))

    combined = f"{title}\n{text}"

    found_brands = []

    for brand in WATCH_BRANDS:
        if re.search(
            r"\b" + re.escape(brand) + r"\b",
            combined,
            re.I,
        ):
            found_brands.append(brand)

    primary_brand = found_brands[0] if found_brands else ""

    sentences = [
        clean_text(sentence)
        for sentence in re.split(
            r"(?<=[.!?])\s+",
            text,
        )
        if len(clean_text(sentence)) >= 35
    ]

    relevant_sentences = []

    relevance_terms = (
        "watch", "watches", "wristwatch", "timepiece",
        "auction", "lot", "reference", "dial",
        "movement", "case", "caliber", "calibre",
        "chronograph", "perpetual", "tourbillon",
        "rolex", "patek", "omega", "cartier",
        "tudor", "seiko", "vacheron", "audemars",
        "christie's", "sotheby's", "phillips",
        "estimate", "sold", "hammer price",
    )

    for sentence in sentences:
        lower = sentence.lower()

        if is_advertising_text(sentence):
            continue

        if any(term in lower for term in relevance_terms):
            relevant_sentences.append(sentence)

    if not relevant_sentences:
        relevant_sentences = [
            sentence
            for sentence in sentences
            if not is_advertising_text(sentence)
        ]

    summary = " ".join(relevant_sentences[:8])[:1500]

    search_terms = []

    if primary_brand:
        search_terms.append(primary_brand)

    for brand in found_brands[1:4]:
        search_terms.append(brand)

    if title:
        search_terms.append(title)

    if not search_terms:
        search_terms.append("Hodinkee watch article")

    return {
        "article_summary": summary or title,
        "primary_subject": title,
        "brand": primary_brand,
        "model": "",
        "reference": "",
        "dial": "",
        "watch_visual_description": (
            f"{primary_brand} watch from the article"
            if primary_brand else title
        ),
        "other_watches": [
            {
                "brand": brand,
                "model": "",
                "reference": "",
                "description": "",
            }
            for brand in found_brands[1:8]
        ],
        "people": [],
        "locations": [],
        "visual_facts": relevant_sentences[:12],
        "search_terms": search_terms[:6],
    }


# ============================================================
# ARTICLE-FIRST AI RESEARCH
# ============================================================

def analyze_entire_article(article):
    fallback = deterministic_research(article)

    if not GEMINI_KEY or GEMINI_DISABLED_FOR_RUN:
        log.warning(
            "Gemini unavailable; using deterministic article research."
        )
        return fallback

    prompt = f"""
You are the research editor and visual researcher for THE CHRONO ARCHIVE.

Read the complete article. Extract only facts supported by it.

IMPORTANT:
- Ignore advertisements, sponsors, insurance copy and newsletters.
- Identify the actual watches discussed in the article.
- If the article is an auction roundup, identify multiple watches.
- Do not invent reference numbers, specifications, colors or history.
- Keep the primary subject grounded in the article.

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

    research = gemini_json(
        prompt,
        temperature=0.15,
        timeout=60,
    )

    if not research:
        log.warning(
            "Article analysis unavailable; using deterministic research."
        )
        return fallback

    for key, default in {
        "brand": fallback["brand"],
        "model": "",
        "reference": "",
        "dial": "",
        "primary_subject": article["title"],
        "article_summary": fallback["article_summary"],
        "watch_visual_description": fallback[
            "watch_visual_description"
        ],
        "other_watches": fallback["other_watches"],
        "people": [],
        "locations": [],
        "visual_facts": fallback["visual_facts"],
        "search_terms": fallback["search_terms"],
    }.items():
        if research.get(key) is None:
            research[key] = default

    # Do not allow empty AI output to erase deterministic discoveries.
    for key in (
        "brand", "article_summary",
        "watch_visual_description",
    ):
        if not clean_text(research.get(key)):
            research[key] = fallback[key]

    log.info(
        "Article research: brand=%s model=%s ref=%s",
        research.get("brand"),
        research.get("model"),
        research.get("reference"),
    )

    return research


# ============================================================
# SCRIPT GENERATION
# ============================================================

def generate_script(article, research, topic_query=""):
    if not GEMINI_KEY or GEMINI_DISABLED_FOR_RUN:
        return fallback_script(article, research)

    focus = (
        f"Additional user topic: {topic_query}\n"
        if topic_query else ""
    )

    prompt = f"""
Write a factual, conversational horology Instagram Reel.

{focus}

RULES:
- Exactly 5 scenes.
- 80-105 spoken words total.
- Scene 1 is a hook, maximum 14 words.
- Scenes 2-4 progress the story with concrete article details.
- Scene 5 ends on an interesting fact or insight grounded in the article.
- Each scene should be 14-24 words, except scene 1 may be shorter.
- No invented facts or specifications.
- Do not include advertisements or unrelated marketing copy.
- Avoid "timeless", "game changer", "testament to", "iconic", "elevate".
- photo_hint describes a literal image for that scene.
- image_search must include exact brand/model/reference when relevant.
- Match the visual to the narration.
- Do not make every scene a watch-face close-up.
- view must be front, back, detail, wrist, people, workshop,
  historical or environment.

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

    data = gemini_json(
        prompt,
        temperature=0.7,
        timeout=60,
    )

    if (
        not data
        or not isinstance(data.get("scenes"), list)
        or len(data["scenes"]) != 5
    ):
        log.warning(
            "AI script unavailable; using article-grounded fallback."
        )
        return fallback_script(article, research)

    valid_views = {
        "front", "back", "detail", "wrist", "people",
        "workshop", "historical", "environment",
    }

    for scene in data["scenes"]:
        scene["voice"] = limit_scene(
            prep_spoken_text(scene.get("voice", ""))
        )

        if is_advertising_text(scene["voice"]):
            scene["voice"] = ""

        scene["photo_hint"] = clean_text(
            scene.get("photo_hint", "")
        )

        scene["image_search"] = clean_text(
            scene.get("image_search", "")
        )

        view = clean_text(
            scene.get("view", "detail")
        ).lower()

        scene["view"] = (
            view if view in valid_views else "detail"
        )

        if not scene["voice"]:
            return fallback_script(article, research)

        if not scene["image_search"]:
            scene["image_search"] = build_scene_query(
                article, research, scene
            )

    data["title"] = (
        clean_text(data.get("title"))
        or article["title"]
    )

    data["caption"] = (
        clean_text(data.get("caption"))
        or article["title"]
    )

    return data


def fallback_script(article, research=None):
    """Five-scene factual fallback that never narrates advertising."""
    research = research or deterministic_research(article)

    text = clean_article_text(article.get("text", ""))
    title = clean_text(article.get("title", "Watch story"))

    sentences = [
        clean_text(sentence)
        for sentence in re.split(
            r"(?<=[.!?])\s+",
            text,
        )
        if len(clean_text(sentence)) > 25
        and not is_advertising_text(sentence)
    ]

    relevance_terms = (
        "watch", "watches", "timepiece", "auction",
        "lot", "reference", "dial", "movement",
        "case", "chronograph", "caliber", "calibre",
        "sold", "estimate", "rolex", "patek",
        "omega", "cartier", "tudor", "seiko",
        "christie's", "sotheby's", "phillips",
    )

    relevant = [
        sentence
        for sentence in sentences
        if any(
            term in sentence.lower()
            for term in relevance_terms
        )
    ]

    if relevant:
        sentences = relevant

    if not sentences:
        sentences = [
            title + ".",
            (
                f"This story comes from "
                f"{'Hodinkee' if 'hodinkee.com' in article.get('url', '') else 'the article'}."
            ),
        ]

    brand = clean_text(research.get("brand", ""))
    model = clean_text(research.get("model", ""))
    reference = clean_text(research.get("reference", ""))

    identity = " ".join(
        item for item in (brand, model, reference)
        if item
    )

    # Use different grounded sentences when available.
    selected = []

    for sentence in sentences:
        if sentence not in selected:
            selected.append(sentence)

        if len(selected) == 5:
            break

    # If fewer than five facts exist, create safe scene transitions.
    # Never invent specifications, prices or model names.
    while len(selected) < 5:
        if len(selected) == 0:
            selected.append(title + ".")
        elif len(selected) == 1:
            selected.append(
                f"The article explores {title}."
            )
        elif identity:
            selected.append(
                f"The watch at the center of this story is "
                f"{identity}."
            )
        else:
            selected.append(
                "The details in this story come from the original article."
            )

    views = [
        "front",
        "detail",
        "historical",
        "back",
        "environment",
    ]

    hints = [
        "front dial photograph",
        "watch dial and case detail",
        "editorial historical watch photograph",
        "watch caseback and movement",
        "watch auction editorial photograph",
    ]

    scenes = []

    for index in range(5):
        line = limit_scene(selected[index], max_words=23)

        scene = {
            "voice": line,
            "view": views[index],
            "photo_hint": (
                f"{identity} {hints[index]}"
                if identity else f"{title} {hints[index]}"
            ),
            "image_search": "",
        }

        scene["image_search"] = build_scene_query(
            article,
            research,
            scene,
        )

        scenes.append(scene)

    return {
        "title": title[:80],
        "caption": (
            title + " #watches #horology #watchcollecting"
        ),
        "scenes": scenes,
    }


# ============================================================
# SCENE IMAGE SEARCH
# ============================================================

def build_scene_query(article, research, scene):
    brand = clean_text(research.get("brand", ""))
    model = clean_text(research.get("model", ""))
    reference = clean_text(research.get("reference", ""))
    hint = clean_text(scene.get("photo_hint", ""))
    view = clean_text(scene.get("view", "detail"))
    title = clean_text(article.get("title", ""))

    identity = " ".join(
        part
        for part in (brand, model, reference)
        if part
    ).strip()

    view_phrases = {
        "front": "front dial face straight on",
        "back": "caseback movement rear view",
        "detail": "macro dial detail close up",
        "wrist": "watch wrist shot",
        "people": "watch collector portrait",
        "workshop": "watchmaking workshop watchmaker bench",
        "historical": "vintage archival photograph",
        "environment": "editorial location photograph",
    }

    view_phrase = view_phrases.get(
        view,
        "editorial photograph",
    )

    # Never append narration to an image search query.
    if identity:
        return " ".join(
            part
            for part in (
                identity,
                hint,
                view_phrase,
                "photograph",
            )
            if part
        )

    return " ".join(
        part
        for part in (
            title,
            hint,
            view_phrase,
            "watch photograph",
        )
        if part
    )


def build_scene_queries(article, research, scene):
    """Prioritize exact identity searches and clean visual queries."""
    brand = clean_text(research.get("brand", ""))
    model = clean_text(research.get("model", ""))
    reference = clean_text(research.get("reference", ""))
    hint = clean_text(scene.get("photo_hint", ""))
    requested = clean_text(scene.get("image_search", ""))
    view = clean_text(scene.get("view", "detail"))
    title = clean_text(article.get("title", ""))

    identity = " ".join(
        part
        for part in (brand, model, reference)
        if part
    ).strip()

    queries = []

    if identity:
        if reference:
            queries.extend([
                f'"{reference}" {brand} {model} watch',
                f"{brand} {reference} original watch photograph",
                f"{brand} {reference} dial close up",
                f"{brand} {reference} vintage auction watch",
                f"{brand} {reference} watch caseback",
            ])

        if hint:
            queries.append(
                f"{identity} {hint} photograph"
            )

        view_queries = {
            "front": [
                f"{identity} front dial face",
                f"{identity} dial photograph",
            ],
            "back": [
                f"{identity} caseback",
                f"{identity} movement caliber photograph",
            ],
            "detail": [
                f"{identity} dial macro detail",
                f"{identity} complication close up",
                f"{identity} watch detail photograph",
            ],
            "wrist": [
                f"{identity} wrist shot",
            ],
            "historical": [
                f"{identity} vintage archive photograph",
            ],
            "people": [
                f"{identity} collector watch photograph",
            ],
            "workshop": [
                f"{identity} watchmaker workshop",
            ],
            "environment": [
                f"{identity} auction editorial photograph",
            ],
        }

        queries.extend(
            view_queries.get(view, [])
        )

        if requested:
            queries.append(requested)

    else:
        # Without a known identity, use article-specific searches.
        # Do not use the scene's narration as search text.
        if hint:
            queries.append(
                f"{title} {hint} photograph"
            )

        if requested:
            queries.append(requested)

        queries.append(
            f"{title} watch editorial photograph"
        )

    for extra in research.get("search_terms", [])[:3]:
        extra = clean_text(extra)

        if extra:
            queries.append(
                f"{identity or title} {extra} photograph"
            )

    unique, seen = [], set()

    for query in queries:
        query = re.sub(r"\s+", " ", query).strip()

        if query and query.lower() not in seen:
            seen.add(query.lower())
            unique.append(query)

    return unique[:12]


def ddg_image_search(query, limit=8):
    results = []

    try:
        page = SESSION.get(
            "https://duckduckgo.com/",
            params={
                "q": query,
                "iax": "images",
                "ia": "images",
            },
            timeout=20,
        )

        page.raise_for_status()

        match = re.search(
            r'vqd=["\']?([^"\']+)["\']?',
            page.text,
        )

        if not match:
            match = re.search(
                r"vqd=([^&\"']+)",
                page.text,
            )

        if not match:
            log.warning(
                "DDG image token not found: %s",
                query,
            )
            return results

        response = SESSION.get(
            "https://duckduckgo.com/i.js",
            params={
                "l": "us-en",
                "o": "json",
                "q": query,
                "vqd": match.group(1),
                "f": ",,,,,",
                "p": "1",
            },
            headers={
                "Referer": "https://duckduckgo.com/"
            },
            timeout=25,
        )

        response.raise_for_status()

        for item in response.json().get("results", []):
            image_url = (
                item.get("image")
                or item.get("url")
            )

            if (
                not image_url
                or not is_photo_url(image_url)
            ):
                continue

            # Search query is deliberately excluded from metadata.
            metadata = " ".join([
                str(item.get("title", "")),
                str(item.get("alt", "")),
                str(item.get("source", "")),
                str(item.get("url", "")),
            ])

            results.append({
                "url": image_url,
                "meta": clean_text(metadata).lower(),
                "is_hero": False,
                "source": item.get("url", ""),
                "search_query": query,
            })

            if len(results) >= limit:
                break

    except Exception as exc:
        log.warning(
            "Image search failed for '%s': %s",
            query,
            exc,
        )

    return results


def search_scene_images(article, research, scene):
    if GEMINI_DISABLED_FOR_RUN or not GEMINI_KEY:
        log.warning(
            "Gemini visual verification unavailable; "
            "skipping unverified image downloads."
        )
        return []

    candidates = []
    seen = set()

    for item in article.get("images", []):
        url = item.get("url", "")

        if url and url not in seen:
            seen.add(url)

            candidates.append({
                "url": url,
                "meta": clean_text(
                    item.get("meta", "")
                ).lower(),
                "is_hero": bool(item.get("is_hero")),
                "source": article.get("url", ""),
                "search_query": "article image",
            })

    queries = build_scene_queries(
        article,
        research,
        scene,
    )

    for index, query in enumerate(queries, 1):
        log.info(
            "IMAGE SEARCH %d/%d: %s",
            index,
            len(queries),
            query,
        )

        for item in ddg_image_search(query, limit=8):
            url = item.get("url", "")

            if url and url not in seen:
                seen.add(url)
                candidates.append(item)

    candidates.sort(
        key=lambda item: metadata_score(
            item, article, research, scene
        ),
        reverse=True,
    )

    log.info(
        "Scene search found %d unique candidates from %d queries",
        len(candidates),
        len(queries),
    )

    return candidates[:MAX_IMAGES_PER_SCENE]


# ============================================================
# IMAGE FILTERING + GEMINI VISUAL JUDGE
# ============================================================

def metadata_score(item, article, research, scene):
    meta = clean_text(
        item.get("meta", "")
    ).lower()

    url = item.get("url", "").lower()
    source = clean_text(
        item.get("source", "")
    ).lower()

    brand = clean_text(
        research.get("brand", "")
    ).lower()

    model = clean_text(
        research.get("model", "")
    ).lower()

    reference = clean_text(
        research.get("reference", "")
    ).lower()

    hint = clean_text(
        scene.get("photo_hint", "")
    ).lower()

    score = 0

    if reference and reference in meta:
        score += 100

    if brand and brand in meta:
        score += 35

    if model and model in meta:
        score += 45

    if reference:
        normalized_ref = (
            reference.replace("/", "-").replace(" ", "")
        )

        normalized_source = (
            source.replace("/", "-").replace(" ", "")
        )

        if (
            normalized_ref
            and normalized_ref in normalized_source
        ):
            score += 60

    hint_words = [
        word
        for word in re.findall(r"[a-z0-9]+", hint)
        if len(word) >= 4
    ]

    for word in hint_words[:8]:
        if word in meta:
            score += 3

    if item.get("is_hero"):
        score += 8

    if any(
        term in meta or term in url
        for term in BAD_IMAGE_TERMS
    ):
        score -= 100

    known_brands = (
        "rolex", "cartier", "omega", "tudor",
        "seiko", "citizen", "casio", "fossil",
        "tag heuer", "patek philippe",
        "audemars piguet", "vacheron constantin",
        "longines", "iwc", "breitling",
    )

    for other_brand in known_brands:
        if (
            other_brand in meta
            and brand
            and other_brand not in brand
            and brand not in other_brand
        ):
            score -= 40

    return score


def is_usable_photo(image):
    width, height = image.size

    if width < 360 or height < 260:
        return False

    if width > height * 2.3 and height < 500:
        return False

    return True


def is_mostly_white_cutout(image):
    small = image.resize(
        (64, 64),
        Image.Resampling.BILINEAR,
    )

    pixels = list(small.getdata())

    bright = sum(
        1
        for r, g, b in pixels
        if r > 242 and g > 242 and b > 242
    )

    return bright / max(1, len(pixels)) > 0.52


def load_image_bytes(raw):
    with Image.open(io.BytesIO(raw)) as image:
        image.load()
        return ImageOps.exif_transpose(image.copy())


def make_backdrop(path, seed=0):
    palettes = [
        (13, 16, 22),
        (20, 17, 15),
        (12, 19, 24),
    ]

    image = Image.new(
        "RGB",
        (WIDTH, HEIGHT),
        palettes[seed % len(palettes)],
    )

    draw = ImageDraw.Draw(image)

    draw.rectangle(
        (76, 280, WIDTH - 76, HEIGHT - 280),
        outline=(49, 54, 64),
        width=2,
    )

    draw.line(
        (190, 1510, WIDTH - 190, 1510),
        fill=(184, 145, 75),
        width=3,
    )

    image.save(path, "JPEG", quality=94)


def compose_photo(source, output, variant=0):
    source = ImageOps.exif_transpose(
        source
    ).convert("RGB")

    if is_mostly_white_cutout(source):
        mx = int(source.width * 0.07)
        my = int(source.height * 0.07)

        if (
            source.width - 2 * mx > 240
            and source.height - 2 * my > 240
        ):
            source = source.crop((
                mx,
                my,
                source.width - mx,
                source.height - my,
            ))

    aspect = source.width / max(1, source.height)

    if aspect <= 0.80:
        canvas = ImageOps.fit(
            source,
            (WIDTH, HEIGHT),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.4),
        )

    else:
        bg = ImageOps.fit(
            source,
            (WIDTH, HEIGHT),
            Image.Resampling.LANCZOS,
        )

        bg = bg.filter(
            ImageFilter.GaussianBlur(40)
        )

        bg = Image.blend(
            bg,
            Image.new(
                "RGB",
                (WIDTH, HEIGHT),
                (8, 10, 14),
            ),
            0.70,
        )

        foreground_height = int(
            min(1500, max(1000, WIDTH / aspect))
        )

        foreground = ImageOps.fit(
            source,
            (WIDTH, foreground_height),
            method=Image.Resampling.LANCZOS,
        )

        mask = Image.new(
            "L",
            (WIDTH, foreground_height),
            255,
        )

        mask_draw = ImageDraw.Draw(mask)
        fade = 70

        for index in range(fade):
            alpha = int(255 * index / fade)

            mask_draw.line(
                [(0, index), (WIDTH, index)],
                fill=alpha,
            )

            mask_draw.line(
                [
                    (0, foreground_height - 1 - index),
                    (WIDTH, foreground_height - 1 - index),
                ],
                fill=alpha,
            )

        canvas = bg

        y = max(
            120,
            min(
                (HEIGHT - foreground_height) // 2 - 120,
                HEIGHT - foreground_height - 420,
            ),
        )

        canvas.paste(
            foreground,
            (0, y),
            mask,
        )

    gradient_height = 820

    gradient = Image.new(
        "L",
        (WIDTH, gradient_height),
    )

    gradient_draw = ImageDraw.Draw(gradient)

    for y in range(gradient_height):
        gradient_draw.line(
            [(0, y), (WIDTH, y)],
            fill=int(
                205 * (y / gradient_height) ** 1.6
            ),
        )

    canvas.paste(
        Image.new(
            "RGB",
            (WIDTH, gradient_height),
            (6, 8, 12),
        ),
        (0, HEIGHT - gradient_height),
        gradient,
    )

    top_height = 340

    top_gradient = Image.new(
        "L",
        (WIDTH, top_height),
    )

    top_draw = ImageDraw.Draw(top_gradient)

    for y in range(top_height):
        top_draw.line(
            [(0, y), (WIDTH, y)],
            fill=int(
                150 * (1 - y / top_height) ** 1.5
            ),
        )

    canvas.paste(
        Image.new(
            "RGB",
            (WIDTH, top_height),
            (6, 8, 12),
        ),
        (0, 0),
        top_gradient,
    )

    canvas.save(output, "JPEG", quality=95)


def judge_image_with_gemini(
    image_path,
    article,
    research,
    scene,
):
    if not GEMINI_KEY or GEMINI_DISABLED_FOR_RUN:
        return {
            "score": 0,
            "reason": "Gemini visual verification unavailable.",
        }

    try:
        image = load_image_bytes(
            Path(image_path).read_bytes()
        )

        image.thumbnail(
            (900, 900),
            Image.Resampling.LANCZOS,
        )

        prompt = f"""
You are a STRICT image editor for THE CHRONO ARCHIVE.

Judge the actual uploaded image. Do not trust its filename,
search query, metadata or assumed identity.

ARTICLE:
{article['title']}
{article['url']}

ARTICLE SUMMARY:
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

Score from 0 to 100.

100 = exact watch and ideal scene match.
90 = correct subject and excellent scene match.
75 = clearly correct and usable.
50 = relevant topic but weak visual match.
30 = generic watch image with uncertain identity.
0 = unrelated or incorrect.

STRICT PENALTIES:
- Clearly wrong watch identity: maximum 15.
- Different brand/model: maximum 10.
- Generic watch without evidence it is the article's watch: maximum 40.
- Unrelated narration or scene: maximum 25.
- Requested person/workshop/history but image is a watch cutout: maximum 35.
- Blurry, tiny, badly cropped, graphic or watermarked: maximum 35.
- Never assume a similar-looking watch is the exact model.
- Be conservative when uncertain.
- Do not reject a clearly correct watch only because its angle differs slightly.

Return JSON only:
{{
 "score": 0,
 "correct_subject": false,
 "scene_match": false,
 "image_quality": false,
 "reason": "brief explanation"
}}
"""

        verdict = gemini_json(
            prompt,
            temperature=0.1,
            timeout=40,
            images=[image],
        )

        if not verdict:
            return {
                "score": 0,
                "reason": "Gemini visual check failed.",
            }

        score = max(
            0,
            min(100, int(verdict.get("score", 0))),
        )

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

        return {
            "score": 0,
            "reason": str(exc),
        }


# ============================================================
# IMAGE PICKER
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
    # Never waste time downloading images when they cannot be judged.
    if not GEMINI_KEY or GEMINI_DISABLED_FOR_RUN:
        log.warning(
            "Visual verification unavailable. "
            "Using designed backdrop for scene %d.",
            seed,
        )

        make_backdrop(output, seed)
        return ""

    candidates = search_scene_images(
        article,
        research,
        scene,
    )

    candidates.sort(
        key=lambda item: metadata_score(
            item, article, research, scene
        ),
        reverse=True,
    )

    best = None
    best_score = -1
    best_reason = ""

    max_judged = min(
        MAX_JUDGED_PER_SCENE,
        len(candidates),
    )

    for index, item in enumerate(
        candidates[:max_judged],
        1,
    ):
        url = item.get("url", "")

        if not url or not is_photo_url(url):
            continue

        cached = verified_cache.get(url)

        if cached:
            cached_score = cached.get("score", 0)

            if cached_score < VISION_MIN_SCORE:
                log.info(
                    "Skipping previously rejected image: %s",
                    url[:160],
                )
                continue

            # A previously verified image can be reused without
            # another Gemini call, but avoid using it twice if possible.
            if url in used_urls:
                continue

        try:
            response = SESSION.get(
                url,
                timeout=25,
            )

            if (
                not response.ok
                or len(response.content) < 12000
            ):
                continue

            raw = response.content
            source_image = load_image_bytes(raw)

            if not is_usable_photo(source_image):
                continue

            candidate_path = output.with_name(
                f"candidate_{seed}_{index}.jpg"
            )

            source_image.convert("RGB").save(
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
                "CANDIDATE %d/%d: score=%d %s",
                index,
                max_judged,
                score,
                reason,
            )

            if url in used_urls:
                score -= 8

            if score > best_score:
                best_score = score
                best = (url, raw)
                best_reason = reason

            if best_score >= 96:
                break

            if GEMINI_DISABLED_FOR_RUN:
                log.error(
                    "Gemini quota exhausted; "
                    "stopping image verification."
                )
                break

        except Exception as exc:
            log.warning(
                "Candidate download/judge failed: %s",
                exc,
            )

    if best and best_score >= VISION_MIN_SCORE:
        url, raw = best

        compose_photo(
            load_image_bytes(raw),
            output,
            variant=seed % 5,
        )

        used_urls.add(url)

        log.info(
            "SELECTED VERIFIED IMAGE score=%d (%s)",
            best_score,
            best_reason,
        )

        return url

    log.warning(
        "No candidate passed visual verification (best=%d).",
        best_score,
    )

    # Article images are also judged, never accepted automatically.
    if not GEMINI_DISABLED_FOR_RUN:
        article_candidates = sorted(
            article.get("images", []),
            key=lambda item: metadata_score(
                item,
                article,
                research,
                scene,
            ),
            reverse=True,
        )

        for index, item in enumerate(
            article_candidates[:12],
            1,
        ):
            url = item.get("url", "")

            if not url or not is_photo_url(url):
                continue

            cached = verified_cache.get(url)

            if cached and cached.get("score", 0) < VISION_MIN_SCORE:
                continue

            try:
                response = SESSION.get(
                    url,
                    timeout=20,
                )

                if (
                    not response.ok
                    or len(response.content) < 12000
                ):
                    continue

                source_image = load_image_bytes(
                    response.content
                )

                if not is_usable_photo(source_image):
                    continue

                temp = output.with_name(
                    f"fallback_{seed}_{index}.jpg"
                )

                source_image.convert("RGB").save(
                    temp,
                    "JPEG",
                    quality=90,
                )

                verdict = judge_image_with_gemini(
                    temp,
                    article,
                    research,
                    scene,
                )

                temp.unlink(missing_ok=True)

                verified_cache[url] = {
                    "score": verdict.get("score", 0),
                    "reason": verdict.get("reason", ""),
                }

                if (
                    verdict.get("score", 0)
                    >= VISION_MIN_SCORE
                ):
                    compose_photo(
                        source_image,
                        output,
                        variant=seed % 5,
                    )

                    used_urls.add(url)

                    log.info(
                        "Selected verified article fallback image: %s",
                        url,
                    )

                    return url

                if GEMINI_DISABLED_FOR_RUN:
                    break

            except Exception as exc:
                log.warning(
                    "Fallback image failed: %s",
                    exc,
                )

    log.error(
        "No verified image found for scene. "
        "Using designed backdrop."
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
                command = [
                    "edge-tts",
                    "--voice",
                    voice,
                    "--text",
                    spoken,
                    "--write-media",
                    str(output),
                ]

                if TTS_RATE:
                    command.append(
                        f"--rate={TTS_RATE}"
                    )

                if TTS_PITCH:
                    command.append(
                        f"--pitch={TTS_PITCH}"
                    )

                run(command, timeout=90)

                if (
                    output.exists()
                    and output.stat().st_size > 1000
                ):
                    return

            except Exception as exc:
                log.warning(
                    "TTS %s attempt %d: %s",
                    voice,
                    attempt + 1,
                    exc,
                )

                time.sleep(2)

    log.error(
        "TTS failed; creating silent audio fallback."
    )

    run([
        "ffmpeg",
        "-y",
        "-f",
        "lavfi",
        "-i",
        "anullsrc=r=44100:cl=stereo",
        "-t",
        "6",
        "-c:a",
        "libmp3lame",
        "-b:a",
        "128k",
        str(output),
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
        path
        for path in MUSIC_DIR.iterdir()
        if path.is_file()
        and path.suffix.lower() in {
            ".mp3", ".wav", ".m4a", ".ogg", ".flac",
        }
    ]

    return random.choice(tracks) if tracks else None


# ============================================================
# SUBTITLES
# ============================================================

def ass_time(seconds):
    seconds = max(0.0, float(seconds))

    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    whole_seconds = int(seconds % 60)
    centiseconds = int(
        (seconds - int(seconds)) * 100
    )

    return (
        f"{hours}:{minutes:02}:{whole_seconds:02}."
        f"{centiseconds:02}"
    )


def caption_chunks(text, max_words=4):
    chunks = []
    current = []

    for word in text.split():
        current.append(word)

        if (
            len(current) >= max_words
            or re.search(r"[.,!?;:]$", word)
        ):
            chunks.append(" ".join(current))
            current = []

    if current:
        chunks.append(" ".join(current))

    return chunks or [text]


def write_ass(text, duration, output):
    chunks = caption_chunks(
        text,
        max_words=4,
    )

    total_words = max(1, len(text.split()))
    events = []
    position = 0

    for chunk in chunks:
        count = len(chunk.split())

        start = (
            duration * position / total_words
        )

        end = (
            duration * (position + count) / total_words
        )

        position += count

        safe = (
            chunk.replace("\\", "\\\\")
            .replace("{", "\\{")
            .replace("}", "\\}")
        )

        events.append(
            f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Caption,,"
            f"0,0,0,,{{\\fad(50,50)\\fscx95\\fscy95"
            f"\\t(0,120,\\fscx100\\fscy100)}}{safe}"
        )

    events.append(
        f"Dialogue: 0,{ass_time(0)},{ass_time(duration)},Brand,,"
        "0,0,0,,THE CHRONO ARCHIVE"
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
        "ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,"
        "MarginL,MarginR,MarginV,Encoding\n"
        "Style: Caption,DejaVu Sans,66,&H00FFFFFF,&H0000FFFF,&H00101010,"
        "&H99000000,1,0,0,0,100,100,0,0,1,5,2,2,90,90,340,1\n"
        "Style: Brand,DejaVu Serif,32,&H005AA1C8,&H0000FFFF,&H00101010,"
        "&H00000000,1,0,0,0,100,100,8,0,1,3,0,8,60,60,150,1\n"
        "\n[Events]\n"
        "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,"
        "Effect,Text\n"
    )

    output.write_text(
        header + "\n".join(events) + "\n",
        encoding="utf-8",
    )


# ============================================================
# VIDEO RENDERING
# ============================================================

def render_scene_clip(
    jpg_path,
    mp3_path,
    ass_path,
    duration,
    output,
    index,
    music_track=None,
):
    total_frames = max(
        1,
        int(round(duration * FPS)),
    )

    denominator = max(
        1,
        total_frames - 1,
    )

    if index % 2:
        zoom_expression = (
            f"1.0+0.045*(1-cos(PI*on/{denominator}))/2"
        )

        x_expression = (
            f"(iw-iw/zoom)*(0.40+0.20*on/{denominator})"
        )

    else:
        zoom_expression = (
            f"1.045-0.045*(1-cos(PI*on/{denominator}))/2"
        )

        x_expression = "(iw-iw/zoom)/2"

    y_expression = "(ih-ih/zoom)/2"

    video_filter = (
        "scale=4320:-2:flags=lanczos,"
        f"zoompan=z='{zoom_expression}':"
        f"x='{x_expression}':y='{y_expression}':"
        f"d={total_frames}:s={WIDTH}x{HEIGHT}:fps={FPS},"
        f"subtitles={ass_path.as_posix()},"
        "format=yuv420p,setsar=1"
    )

    fade_out_start = max(
        0.0,
        duration - 0.9,
    )

    gain = max(
        0.02,
        min(0.65, MUSIC_GAIN),
    )

    inputs = [
        "-loop",
        "1",
        "-i",
        str(jpg_path),
        "-i",
        str(mp3_path),
    ]

    if music_track:
        inputs.extend([
            "-stream_loop",
            "-1",
            "-i",
            str(music_track),
        ])

        audio_filter = (
            "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:"
            "channel_layouts=stereo,volume=1.08[voice];"
            f"[2:a]aformat=sample_fmts=fltp:sample_rates=44100:"
            f"channel_layouts=stereo,atrim=0:{duration:.3f},"
            f"asetpts=PTS-STARTPTS,volume={gain:.3f},"
            "afade=t=in:st=0:d=0.7,"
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
            "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:"
            "channel_layouts=stereo,volume=1.08[voice];"
            f"aevalsrc='{chord}':s=44100:c=stereo:d={duration:.3f},"
            f"lowpass=f=480,volume={gain},"
            "afade=t=in:st=0:d=0.7,"
            f"afade=t=out:st={fade_out_start:.3f}:d=0.9[music];"
            f"[voice][music]amix=inputs=2:duration=first:normalize=0,"
            f"{LOUDNORM}[aout]"
        )

    run([
        "ffmpeg",
        "-y",
        *inputs,
        "-filter_complex",
        f"{video_filter}[vout];{audio_filter}",
        "-map",
        "[vout]",
        "-map",
        "[aout]",
        "-t",
        f"{duration:.3f}",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "19",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-shortest",
        str(output),
    ], timeout=300)


def concat_clips_with_xfade(
    clips,
    durations,
    output,
):
    if not clips:
        raise RuntimeError(
            "No scene clips to concatenate."
        )

    if len(clips) == 1:
        run([
            "ffmpeg",
            "-y",
            "-i",
            str(clips[0]),
            "-af",
            LOUDNORM,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "19",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "44100",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            str(output),
        ], timeout=240)

        return

    transitions = [
        "fade",
        "wipeleft",
        "smoothleft",
        "fade",
    ]

    inputs = []

    for clip in clips:
        inputs.extend([
            "-i",
            str(clip),
        ])

    parts = []
    previous_video = "[0:v]"
    previous_audio = "[0:a]"
    elapsed = durations[0]

    for index in range(1, len(clips)):
        transition_duration = min(
            XFADE_SEC,
            durations[index - 1] * 0.2,
            durations[index] * 0.2,
        )

        offset = max(
            0.0,
            elapsed - transition_duration,
        )

        next_video = f"[v{index}]"
        next_audio = f"[a{index}]"

        transition = transitions[
            (index - 1) % len(transitions)
        ]

        parts.append(
            f"{previous_video}[{index}:v]"
            f"xfade=transition={transition}:"
            f"duration={transition_duration:.3f}:"
            f"offset={offset:.3f},format=yuv420p{next_video}"
        )

        parts.append(
            f"{previous_audio}[{index}:a]"
            f"acrossfade=d={transition_duration:.3f}:"
            f"c1=tri:c2=tri{next_audio}"
        )

        previous_video = next_video
        previous_audio = next_audio

        elapsed = offset + durations[index]

    parts.append(
        f"{previous_audio}{LOUDNORM}[aout]"
    )

    run([
        "ffmpeg",
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(parts),
        "-map",
        previous_video,
        "-map",
        "[aout]",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "19",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-movflags",
        "+faststart",
        str(output),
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
        "gh",
        "release",
        "upload",
        "latest-reel",
        str(path),
        "--repo",
        REPO,
        "--clobber",
    ], timeout=120)

    return (
        f"https://github.com/{REPO}/releases/download/"
        f"latest-reel/{path.name}"
    )


# ============================================================
# INSTAGRAM
# ============================================================

def publish_reel_to_instagram(video_url, caption):
    if not (
        PUBLISH
        and IG_USER_ID
        and IG_TOKEN
        and video_url
    ):
        log.info(
            "Instagram Reel publishing skipped."
        )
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
            f"Instagram Reel container failed: "
            f"{create.status_code} {create.text}"
        )

    creation_id = create.json().get("id")

    if not creation_id:
        raise RuntimeError(
            "Instagram returned no Reel creation ID."
        )

    for _ in range(36):
        time.sleep(10)

        status = SESSION.get(
            f"{GRAPH_API_BASE}/{creation_id}",
            params={
                "fields": "status_code",
                "access_token": IG_TOKEN,
            },
            timeout=25,
        )

        status.raise_for_status()

        code = status.json().get("status_code")

        if code == "FINISHED":
            break

        if code == "ERROR":
            raise RuntimeError(
                f"Instagram Reel processing error: {status.text}"
            )

    else:
        raise RuntimeError(
            "Instagram Reel processing timed out."
        )

    publish = SESSION.post(
        f"{GRAPH_API_BASE}/{IG_USER_ID}/media_publish",
        data={
            "creation_id": creation_id,
            "access_token": IG_TOKEN,
        },
        timeout=40,
    )

    publish.raise_for_status()

    log.info(
        "PUBLISHED REEL: %s",
        publish.json(),
    )


def check_instagram_token():
    global PUBLISH

    if not (
        PUBLISH
        and IG_USER_ID
        and IG_TOKEN
    ):
        return True

    try:
        response = SESSION.get(
            f"{GRAPH_API_BASE}/{IG_USER_ID}",
            params={
                "fields": "id",
                "access_token": IG_TOKEN,
            },
            timeout=20,
        )

        if response.ok:
            return True

        message = response.text[:500]

    except Exception as exc:
        log.warning(
            "Instagram token check failed: %s",
            exc,
        )
        return True

    log.error(
        "Instagram token rejected: %s",
        message,
    )

    PUBLISH = False
    return False


# ============================================================
# REEL ORCHESTRATION
# ============================================================

def choose_article(
    candidates,
    picked_urls,
    topic_query="",
):
    used = load_used()
    query = clean_text(topic_query).lower()

    if query.startswith(("http://", "https://")):
        return {
            "title": "Selected article",
            "url": query,
            "summary": "",
        }

    def score(candidate):
        blob = " ".join([
            candidate.get("title", ""),
            candidate.get("summary", ""),
            candidate.get("url", ""),
        ]).lower()

        value = 0

        if query and query in blob:
            value += 100

        for term in re.findall(
            r"[a-z0-9]{2,}",
            query,
        ):
            if term in blob:
                value += 10

        if candidate.get("url") in picked_urls:
            value -= 10000

        if candidate.get("url") in used:
            value -= 30

        return value

    ranked = sorted(
        candidates,
        key=score,
        reverse=True,
    )

    if query:
        for candidate in ranked:
            if (
                candidate.get("url") not in picked_urls
                and score(candidate) > 0
            ):
                return candidate

    fresh = [
        candidate
        for candidate in ranked
        if candidate.get("url") not in used
        and candidate.get("url") not in picked_urls
    ]

    available = fresh or [
        candidate
        for candidate in ranked
        if candidate.get("url") not in picked_urls
    ] or ranked

    if not available:
        raise RuntimeError(
            "No articles found."
        )

    return random.choice(
        available[:min(12, len(available))]
    )


def build_single_reel(
    candidates,
    picked_urls,
    batch_idx,
    total_reels,
):
    candidate = choose_article(
        candidates,
        picked_urls,
        TOPIC_QUERY,
    )

    article = scrape_article(candidate)

    if article.get("url"):
        picked_urls.add(article["url"])
        save_used(article["url"])

    if len(article.get("text", "")) < 200:
        log.warning(
            "Article is short; proceeding with available content."
        )

    log.info("=" * 70)
    log.info("READING AND ANALYZING FULL ARTICLE")
    log.info("TITLE: %s", article["title"])
    log.info("URL: %s", article["url"])
    log.info(
        "ARTICLE TEXT LENGTH: %d",
        len(article.get("text", "")),
    )
    log.info("=" * 70)

    research = analyze_entire_article(article)

    (WORK / "last_article_analysis.json").write_text(
        json.dumps(
            research,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    log.info("ARTICLE ANALYSIS COMPLETE")
    log.info(
        "SUBJECT: %s",
        research.get("primary_subject"),
    )

    log.info(
        "WATCH: %s %s %s",
        research.get("brand"),
        research.get("model"),
        research.get("reference"),
    )

    script = generate_script(
        article,
        research,
        topic_query=TOPIC_QUERY,
    )

    music_track = pick_local_music_track()

    run_id = hashlib.sha256(
        (
            f"{datetime.now(timezone.utc).isoformat()}-"
            f"{batch_idx}-{article['url']}"
        ).encode()
    ).hexdigest()[:10]

    scene_dir = WORK / run_id
    scene_dir.mkdir(
        parents=True,
        exist_ok=True,
    )

    used_urls = set()
    verified_cache = {}
    scene_mp4s = []
    scene_durations = []

    for index, scene in enumerate(
        script["scenes"][:5],
        1,
    ):
        voice = str(
            scene.get("voice") or ""
        ).strip()

        hint = clean_text(
            scene.get("photo_hint", "")
        )

        search_query = clean_text(
            scene.get("image_search", "")
        )

        if not voice:
            voice = article["title"]

        log.info("=" * 60)
        log.info("SCENE %d/5", index)
        log.info("VOICE: %s", voice)
        log.info("VISUAL: %s", hint)
        log.info("SEARCH: %s", search_query)
        log.info("=" * 60)

        mp3 = scene_dir / f"scene_{index}.mp3"
        jpg = scene_dir / f"scene_{index}.jpg"
        ass = scene_dir / f"scene_{index}.ass"
        mp4 = scene_dir / f"scene_{index}.mp4"

        tts_mp3(voice, mp3)

        duration = audio_duration(mp3)

        download_scene_image(
            article,
            research,
            scene,
            jpg,
            used_urls,
            verified_cache,
            seed=index + batch_idx,
        )

        write_ass(
            voice,
            duration,
            ass,
        )

        render_scene_clip(
            jpg,
            mp3,
            ass,
            duration,
            mp4,
            index,
            music_track=music_track,
        )

        scene_mp4s.append(mp4)
        scene_durations.append(duration)

    stamp = datetime.now(
        timezone.utc
    ).strftime("%Y%m%d-%H%M%S")

    filename = (
        f"{stamp}-b{batch_idx + 1}-chrono-reel.mp4"
    )

    final_mp4 = REELS / filename

    concat_clips_with_xfade(
        scene_mp4s,
        scene_durations,
        final_mp4,
    )

    caption = str(
        script.get("caption") or article["title"]
    ).strip()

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
                "scene": index + 1,
                "voice": script["scenes"][index].get("voice"),
                "hint": script["scenes"][index].get("photo_hint"),
                "image_search": script["scenes"][index].get(
                    "image_search"
                ),
            }
            for index in range(len(script["scenes"]))
        ],
    }

    json_path = REELS / filename.replace(
        ".mp4",
        ".json",
    )

    json_path.write_text(
        json.dumps(
            metadata,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    if PUBLISH and IG_USER_ID and IG_TOKEN:
        hosted_url = upload_release_asset(final_mp4)

        if not hosted_url and PUBLIC_REEL_BASE_URL:
            hosted_url = (
                f"{PUBLIC_REEL_BASE_URL}/{filename}"
            )

        publish_reel_to_instagram(
            hosted_url,
            caption,
        )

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
    WORK.mkdir(
        parents=True,
        exist_ok=True,
    )

    REELS.mkdir(
        parents=True,
        exist_ok=True,
    )

    if not GEMINI_KEY:
        log.warning(
            "GEMINI_KEY missing: article analysis and "
            "visual judging unavailable."
        )

    check_instagram_token()

    candidates = fetch_candidates()

    if not candidates:
        raise RuntimeError(
            "No Hodinkee articles discovered."
        )

    picked_urls = set()

    for index in range(REEL_COUNT):
        log.info(
            "GENERATING REEL %d/%d — topic=%r",
            index + 1,
            REEL_COUNT,
            TOPIC_QUERY,
        )

        build_single_reel(
            candidates,
            picked_urls,
            batch_idx=index,
            total_reels=REEL_COUNT,
        )

        if (
            index + 1 < REEL_COUNT
            and PUBLISH
            and IG_USER_ID
            and IG_TOKEN
        ):
            time.sleep(8)


if __name__ == "__main__":
    main()
