#!/usr/bin/env python3
"""THE CHRONO ARCHIVE — Watch-story Reel generator.

Supports:
- Topic / article selection via TOPIC_QUERY (keyword or Hodinkee URL)
- Batch generation of 1 to 10 Reels at once via REEL_COUNT
- Conversational scripts + free Piper neural TTS (with free edge-tts backup) + warm music bed
- Scene-matched article photos with global web image fallback & word-to-image vision check
- Editorial card framing + crossfades + GitHub Release + Instagram Reels publish
"""

import base64
import hashlib
import html
import json
import logging
import mimetypes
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
from PIL import Image, ImageDraw, ImageFilter, ImageOps

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
REELS = ROOT / "reels"
MUSIC_DIR = ROOT / "music"
USED_FILE = REELS / "used_articles.json"

GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash"]

REEL_COUNT = max(1, min(10, int(os.getenv("REEL_COUNT", "1").strip() or "1")))
TOPIC_QUERY = os.getenv("TOPIC_QUERY", "").strip()

PIPER_MODEL = os.getenv("PIPER_MODEL", "/tmp/piper-voices/en_US-lessac-medium.onnx").strip()
TTS_VOICE = os.getenv("TTS_VOICE", "en_US-lessac-medium").strip()
TTS_RATE = os.getenv("TTS_RATE", "+2%").strip()
TTS_PITCH = os.getenv("TTS_PITCH", "-1Hz").strip()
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
XFADE_SEC = 0.25
MIN_ARTICLE_CHARS = 250

BAD_IMAGE_TERMS = (
    "logo", "avatar", "icon", "sprite", "author", "badge", "collage",
    "comparison", "banner", "header", "sponsor", "promo", "newsletter",
    "shop-banner", "related", "placeholder", "recommended", "trending",
    "more-stories", "sidebar",
)

HOOK_STYLES = [
    "Drop a punchy collector tension or surprising article fact in the first 6 words—no throat-clearing.",
    "Open like a sharp watch friend pointing out a detail everyone else walked past.",
    "Start right on the weirdest or boldest design/engineering choice in the story.",
    "Open with a quick 'wait a second' contrast from the article that makes people lean in.",
    "Start mid-thought with real momentum—short, punchy, zero hype or buzzwords.",
]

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


def prep_spoken_text(text):
    """Shape punctuation and phrasing so TTS sounds natural and conversational."""
    t = clean_text(text)
    t = t.replace(" — ", ", ")
    t = re.sub(r"\s+([,.!?])", r"\1", t)
    return t.strip()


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
        if parsed.scheme not in ("http", "https"):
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
            if candidates:
                break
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

    return candidates[:50]


def scrape_article(candidate):
    url = candidate["url"]
    try:
        response = SESSION.get(url, timeout=30)
        response.raise_for_status()
        parser = ArticleParser(response.url)
        parser.feed(response.text)
        body = " ".join(parser.paragraphs)[:9000]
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
    q = (topic_query or "").strip()

    if q:
        if q.startswith("http://") or q.startswith("https://"):
            return {"title": "Selected Hodinkee Story", "url": q, "summary": ""}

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
            elif c.get("url") in used:
                s -= 15
            return s

        ranked = sorted(candidates, key=match_score, reverse=True)
        for c in ranked:
            if c.get("url") not in picked_urls and match_score(c) > 0:
                log.info("Matched topic '%s' -> %s", q, c.get("url"))
                return c

        for c in ranked:
            if c.get("url") not in picked_urls:
                log.info("No exact match for '%s'; using best candidate %s", q, c.get("url"))
                return c

    fresh = [c for c in candidates if c.get("url") not in used and c.get("url") not in picked_urls]
    unpicked = [c for c in candidates if c.get("url") not in picked_urls]
    pool = fresh or unpicked or candidates
    if not pool:
        raise RuntimeError("No Hodinkee articles were discovered.")

    pool = sorted(
        pool,
        key=lambda c: (
            bool(c.get("summary")),
            len(c.get("summary", "")),
        ),
        reverse=True,
    )[:16]
    return random.choice(pool)


def fallback_script(article, topic_query=""):
    title = article["title"]
    excerpt = clean_text(article["text"])[:500]
    if not excerpt:
        excerpt = "The article digs into a watchmaking choice that most people miss."
    focus_line = f" Focusing on {topic_query}." if topic_query else ""
    return {
        "title": title[:85],
        "caption": (
            f"{title[:120]} — worth a closer look. "
            "#watches #horology #watchmaking #watchcollector"
        ),
        "scenes": [
            {
                "voice": f"Wait a second—look closely at {title}.{focus_line} Something here isn't ordinary.",
                "view": "front",
                "photo_hint": f"{title} {topic_query}".strip(),
            },
            {
                "voice": excerpt[:210],
                "view": "front",
                "photo_hint": f"{title} dial {topic_query}".strip(),
            },
            {
                "voice": "What's cool is why they made that call—and what it changes on the wrist.",
                "view": "back",
                "photo_hint": f"{title} caseback movement {topic_query}".strip(),
            },
            {
                "voice": "Small design calls like this are usually what separate a forgettable watch from a keeper.",
                "view": "detail",
                "photo_hint": f"{title} detail {topic_query}".strip(),
            },
            {
                "voice": "Would you wear this as-is, or is there one detail you'd change?",
                "view": "front",
                "photo_hint": title,
            },
        ],
    }


def generate_script(article, topic_query="", batch_idx=0):
    if not GEMINI_KEY:
        log.warning("GEMINI_KEY missing; using grounded fallback script.")
        return fallback_script(article, topic_query=topic_query)

    image_context = [
        clean_text(image.get("meta", ""))[:160]
        for image in article.get("images", [])[:12]
    ]
    hook = HOOK_STYLES[(batch_idx + random.randint(0, len(HOOK_STYLES) - 1)) % len(HOOK_STYLES)]
    focus_instruction = (
        f"USER TOPIC FOCUS: Lean into '{topic_query}' where supported by the article.\n"
        if topic_query else ""
    )

    prompt = f"""You are a sharp, knowledgeable watch enthusiast writing a spoken script for an Instagram Reel.
Write like a real person talking to a fellow collector—natural, conversational, observant, never stiff or salesy.

USE ONLY THE SUPPLIED ARTICLE:
- Every fact, number, name, or detail must come straight from the article text.
- Never invent prices, specs, dates, materials, movements, quotes, or availability.
- Do not guess a watch brand or model if the article doesn't state it.
{focus_instruction}
HOW TO WRITE FOR SPOKEN AUDIO:
- Exactly 5 scenes, ~36–46 seconds total spoken (roughly 95–120 words).
- Scene 1 (Hook): Grab attention immediately with a real detail, tension, or surprise from the article. No "Hey guys", no "In the world of watches", no clickbait fluff.
- Scene 2: Plain-spoken setup of what the story is actually about.
- Scene 3: The sharpest technical, design, historical, or human detail from the piece.
- Scene 4: Why watch people actually care—the collector takeaway.
- Scene 5: A natural, specific question that invites a real comment.
- Use contractions ("it's", "don't", "there's"), short sentences, and varied rhythm so it sounds spoken, not read.
- Ban cliché AI/marketing phrases ("timeless elegance", "game changer", "testament to", "pinnacle", "elevates").
- Each scene must move the story forward without repeating earlier points.
- photo_hint must describe a concrete visual subject matching what's spoken in that scene.
- view must be one of: front, back, detail, wrist, people, workshop.
- Caption: one crisp hook line, brief Hodinkee credit, and 3–5 relevant hashtags.
- Return ONLY valid JSON:
{{"title":"...", "caption":"...", "scenes":[{{"voice":"...", "view":"front", "photo_hint":"..."}}]}}

HOOK DIRECTION: {hook}
ARTICLE TITLE: {article['title']}
ARTICLE URL: {article['url']}
IMAGE CONTEXTS: {json.dumps(image_context)}
ARTICLE TEXT:
{article['text'][:7600]}"""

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
                            "temperature": 0.85,
                        },
                    },
                    timeout=55,
                )
                if response.status_code in (429, 500, 502, 503, 504):
                    time.sleep(4 * (attempt + 1))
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
                    scene["voice"] = prep_spoken_text(scene.get("voice"))
                    scene["photo_hint"] = clean_text(scene.get("photo_hint"))
                    view = str(scene.get("view", "detail")).lower()
                    scene["view"] = view if view in {
                        "front", "back", "detail", "wrist", "people", "workshop"
                    } else "detail"
                    if len(scene["voice"]) < 15:
                        raise ValueError("A scene has insufficient narration.")
                data["scenes"] = scenes
                data["title"] = clean_text(data.get("title")) or article["title"]
                data["caption"] = clean_text(data.get("caption")) or article["title"]
                return data
            except Exception as exc:
                log.warning("Script generation failed (%s): %s", model, exc)
                time.sleep(2)

    log.warning("All Gemini attempts failed; using fallback script.")
    return fallback_script(article, topic_query=topic_query)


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

    if any(term in meta for term in BAD_IMAGE_TERMS):
        score -= 100
    return score


def verify_image_with_gemini(img_path, article_title, voice_text, photo_hint):
    """Check if the image actually lines up with the scene words & subject."""
    if not GEMINI_KEY:
        return True

    mime = mimetypes.guess_type(str(img_path))[0] or "image/jpeg"
    tmp_prev = img_path.with_name(f"{img_path.stem}_vision.jpg")
    try:
        with Image.open(img_path) as im:
            preview = im.copy()
            preview.thumbnail((768, 768))
            preview.convert("RGB").save(tmp_prev, "JPEG", quality=80)

        b64 = base64.b64encode(tmp_prev.read_bytes()).decode("ascii")
        prompt = (
            "You are checking word-to-image correspondence for a watch Reel scene.\n"
            f"Article topic: {article_title}\n"
            f"Spoken narration: {voice_text}\n"
            f"Visual hint: {photo_hint}\n\n"
            "Does this image line up well with what is being spoken and shown in this scene "
            "(matching the watch/subject/detail rather than a mismatched or unrelated photo)?\n"
            'Reply with JSON only: {"match": true/false, "reason": "short phrase"}'
        )

        for model in ["gemini-flash-latest", "gemini-flash-lite-latest"]:
            resp = SESSION.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                params={"key": GEMINI_KEY},
                json={
                    "contents": [{
                        "role": "user",
                        "parts": [
                            {"text": prompt},
                            {"inline_data": {"mime_type": mime, "data": b64}},
                        ],
                    }],
                    "generationConfig": {"responseMimeType": "application/json", "temperature": 0.15},
                },
                timeout=30,
            )
            if not resp.ok:
                continue
            parts = resp.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
            raw = "".join(p.get("text", "") for p in parts).strip()
            raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
            start, end = raw.find("{"), raw.rfind("}")
            if start != -1 and end != -1:
                verdict = json.loads(raw[start:end + 1])
                matched = bool(verdict.get("match"))
                log.info("Word-image check (%s): %s (%s)", model, matched, verdict.get("reason", ""))
                return matched
    except Exception as exc:
        log.warning("Word-image check skipped: %s", exc)
    finally:
        tmp_prev.unlink(missing_ok=True)

    return True


def search_web_images(query, limit=6):
    """Search Wikimedia Commons & Openverse for public images matching a scene topic."""
    results = []
    q = clean_text(query)[:100]
    if not q:
        return results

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
                if u:
                    results.append({"url": u, "meta": f"{page.get('title', '')} {desc}".lower()})
    except Exception as exc:
        log.warning("Wikimedia image search failed: %s", exc)

    try:
        r = SESSION.get(
            "https://api.openverse.org/v1/images/",
            params={"q": q, "page_size": str(limit)},
            timeout=15,
        )
        if r.ok:
            for item in (r.json().get("results") or []):
                u = item.get("url", "")
                if u:
                    results.append({"url": u, "meta": clean_text(item.get("title", "")).lower()})
    except Exception as exc:
        log.warning("Openverse image search failed: %s", exc)

    return results[: limit * 2]


def is_usable_photo(image):
    width, height = image.size
    if width < 240 or height < 180:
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


def compose_photo(source, output):
    source = ImageOps.exif_transpose(source).convert("RGB")
    if is_mostly_white_cutout(source):
        mx = int(source.width * 0.08)
        my = int(source.height * 0.08)
        if source.width - 2 * mx > 240 and source.height - 2 * my > 240:
            source = source.crop((mx, my, source.width - mx, source.height - my))

    background = ImageOps.fit(source, (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS)
    background = background.filter(ImageFilter.GaussianBlur(38))
    background = Image.blend(
        background,
        Image.new("RGB", (WIDTH, HEIGHT), (8, 10, 14)),
        0.76,
    )

    aspect = source.width / max(1, source.height)
    if aspect >= 1.25:
        max_w, max_h = 1012, 1140
    elif aspect <= 0.8:
        max_w, max_h = 960, 1280
    else:
        max_w, max_h = 990, 1220

    scale = min(max_w / source.width, max_h / source.height, 1.32)
    fg = source.resize(
        (max(1, int(round(source.width * scale))), max(1, int(round(source.height * scale)))),
        Image.Resampling.LANCZOS,
    )
    pad = 12
    card = Image.new("RGB", (fg.width + pad * 2, fg.height + pad * 2), (29, 32, 39))
    card.paste(fg, (pad, pad))
    x = (WIDTH - card.width) // 2
    y = max(140, min((HEIGHT - card.height) // 2 - 75, 1340 - card.height))
    draw = ImageDraw.Draw(background)
    draw.rectangle(
        (x - 2, y - 2, x + card.width + 1, y + card.height + 1),
        outline=(108, 112, 122),
        width=2,
    )
    background.paste(card, (x, y))
    background.save(output, "JPEG", quality=95)


def _try_download_and_compose(url, title, voice_text, hint, output, check_vision=True):
    if not url:
        return False
    try:
        response = SESSION.get(url, timeout=25)
        if not response.ok or len(response.content) < 3500:
            return False
        temp = output.with_suffix(".download")
        temp.write_bytes(response.content)
        try:
            with Image.open(temp) as image:
                if not is_usable_photo(image):
                    return False
                compose_photo(image, output)
            if check_vision and not verify_image_with_gemini(output, title, voice_text, hint):
                return False
            return True
        finally:
            temp.unlink(missing_ok=True)
    except Exception as exc:
        log.warning("Image candidate failed (%s): %s", url, exc)
        return False


def download_scene_image(images, hint, title, view, voice_text, output, used_urls, seed):
    ranked = sorted(
        images,
        key=lambda item: image_score(item, hint, title, view),
        reverse=True,
    )

    # 1. Try top article images that match the scene words
    for item in ranked[:7]:
        url = item.get("url", "")
        if url in used_urls:
            continue
        if _try_download_and_compose(url, title, voice_text, hint, output, check_vision=True):
            used_urls.add(url)
            log.info("Selected article image: %s", url)
            return

    # 2. Search web for a better match when article shots don't line up
    queries = [q for q in [hint, f"{title} watch", "mechanical watch movement"] if q]
    for q in queries:
        log.info("Searching web for scene %s image: %s", seed, q)
        for item in search_web_images(q, limit=6):
            url = item.get("url", "")
            if url in used_urls:
                continue
            if _try_download_and_compose(url, title, voice_text, hint, output, check_vision=True):
                used_urls.add(url)
                log.info("Selected web image: %s", url)
                return

    # 3. Always prefer an actual usable photo over a blank dark backdrop
    for item in ranked:
        url = item.get("url", "")
        if url in used_urls and len(ranked) > 1:
            continue
        if _try_download_and_compose(url, title, voice_text, hint, output, check_vision=False):
            used_urls.add(url)
            log.info("Selected fallback article photo: %s", url)
            return

    for item in ranked:
        url = item.get("url", "")
        if _try_download_and_compose(url, title, voice_text, hint, output, check_vision=False):
            used_urls.add(url)
            log.info("Reused fallback article photo: %s", url)
            return

    log.warning("No usable image found for scene %s; using editorial backdrop.", seed)
    make_backdrop(output, seed)


def tts_mp3(text, output):
    """Free neural voiceover: Piper first, then free edge-tts backup."""
    spoken = prep_spoken_text(text)
    output.unlink(missing_ok=True)
    wav_tmp = output.with_suffix(".wav")

    # 1. Free local Piper neural TTS
    if PIPER_MODEL and Path(PIPER_MODEL).exists():
        try:
            run(
                ["piper", "--model", PIPER_MODEL, "--output_file", str(wav_tmp)],
                input_text=spoken,
                timeout=90,
            )
            if wav_tmp.exists() and wav_tmp.stat().st_size > 1000:
                run([
                    "ffmpeg", "-y", "-i", str(wav_tmp),
                    "-c:a", "libmp3lame", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                    str(output),
                ], timeout=45)
                wav_tmp.unlink(missing_ok=True)
                if output.exists() and output.stat().st_size > 1000:
                    return
        except Exception as exc:
            log.warning("Piper TTS failed, falling back to edge-tts: %s", exc)
        finally:
            wav_tmp.unlink(missing_ok=True)

    # 2. Free edge-tts fallback
    voices = []
    for voice in EDGE_VOICES:
        if voice and voice not in voices:
            voices.append(voice)

    for voice in voices:
        for attempt in range(2):
            try:
                cmd = ["edge-tts", "--voice", voice, "--text", spoken, "--write-media", str(output)]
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
            f"[voice][music]amix=inputs=2:duration=first:weights=1.0 {gain:.3f}:normalize=0[aout]"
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
            f"[voice][music]amix=inputs=2:duration=first:weights=1.0 {gain:.3f}:normalize=0[aout]"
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


def upload_release_asset(mp4_path):
    if not (GH_TOKEN and REPO):
        return ""
    run([
        "gh", "release", "upload", "latest-reel", str(mp4_path),
        "--repo", REPO, "--clobber",
    ], timeout=120)
    return f"https://github.com/{REPO}/releases/download/latest-reel/{mp4_path.name}"


def publish_reel_to_instagram(video_url, caption):
    if not (IG_USER_ID and IG_ACCESS_TOKEN and video_url):
        log.info("Instagram publishing skipped (configure IG_USER_ID, IG_ACCESS_TOKEN, and public video_url to auto-post)")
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


def build_single_reel(candidates, picked_urls, batch_idx, total_reels):
    chosen = choose_article(candidates, picked_urls, topic_query=TOPIC_QUERY)
    article = scrape_article(chosen)
    if article.get("url"):
        picked_urls.add(article["url"])
        save_used(article["url"])

    script = generate_script(article, topic_query=TOPIC_QUERY, batch_idx=batch_idx)
    music_track = pick_local_music_track()

    run_id = hashlib.sha256(
        f"{datetime.now(timezone.utc).isoformat()}-{batch_idx}-{article['url']}".encode()
    ).hexdigest()[:10]
    scene_dir = WORK / run_id
    scene_dir.mkdir(parents=True, exist_ok=True)

    used_urls = set()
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
            article.get("images") or [],
            photo_hint,
            article.get("title") or "",
            view_pref,
            voice_text,
            jpg,
            used_urls,
            seed=idx + batch_idx,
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

    if IG_USER_ID and IG_ACCESS_TOKEN:
        hosted_url = upload_release_asset(final_mp4) or (
            f"{PUBLIC_REEL_BASE_URL}/{out_name}" if PUBLIC_REEL_BASE_URL else ""
        )
        publish_reel_to_instagram(hosted_url, caption)
    else:
        publish_reel_to_instagram("", caption)

    log.info("DONE (%d/%d): %s", batch_idx + 1, total_reels, final_mp4)


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    REELS.mkdir(parents=True, exist_ok=True)

    candidates = fetch_candidates()
    picked_urls = set()

    for i in range(REEL_COUNT):
        log.info("Generating Reel %d of %d (topic=%r)...", i + 1, REEL_COUNT, TOPIC_QUERY)
        build_single_reel(candidates, picked_urls, batch_idx=i, total_reels=REEL_COUNT)
        if i + 1 < REEL_COUNT and IG_USER_ID and IG_ACCESS_TOKEN:
            time.sleep(5)


if __name__ == "__main__":
    main()
