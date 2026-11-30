#!/usr/bin/env python3
# THE CHRONO ARCHIVE — automated watch-documentary Reel factory
# Python 3.11 | GitHub Actions | Gemini API | Google News RSS | Wikimedia Commons | Edge TTS | FFmpeg

import hashlib
import html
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
from urllib.parse import quote, unquote

import requests
from PIL import Image, ImageDraw, ImageFont

# ============================== CONFIG ==================================

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
REELS = ROOT / "reels"
HISTORY_FILE = ROOT / "history.json"

API_KEY = os.getenv("GEMINI_KEY", "").strip()
ENV_MODEL = os.getenv("GEMINI_MODEL", "").strip()

PREFERRED_MODELS = [
    m for m in [
        ENV_MODEL,
        "gemini-flash-latest",
        "gemini-flash-lite-latest",
        "gemini-3-flash-preview",
        "gemini-2.5-flash-lite",
        "gemini-2.5-flash",
    ]
    if m
]

MAX_REELS = int(os.getenv("MAX_STORIES_PER_RUN", "1"))
MAX_CANDIDATES = int(os.getenv("MAX_CANDIDATES", "18"))
SCENES_MIN = 5
SCENES_MAX = 6
SHOTS_PER_SCENE = 2
FPS = 30
WIDTH = 1080
HEIGHT = 1920
VOICE = os.getenv("TTS_VOICE", "en-US-AndrewNeural")
MAX_ARTICLE_CHARS = 8000
GEMINI_MIN_INTERVAL = float(os.getenv("GEMINI_MIN_INTERVAL", "4.0"))
COMMONS_MIN_INTERVAL = float(os.getenv("COMMONS_MIN_INTERVAL", "1.3"))

NEWS_QUERIES = [
    "watchmaking horology watch industry news",
    "luxury watch industry news",
    "Rolex watch news",
    "Omega watch news",
    "independent watchmaker news",
    "vintage watch auction news",
    "new mechanical watch release",
]

MIN_IMAGE_BYTES = 10000
MAX_IMAGE_SEARCH_RESULTS = 12
RETRY_FAILED_STORIES = True

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "TheChronoArchive/2.6 (automated documentary research; GitHub repository)"
})

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
log = logging.getLogger("chrono")

_RESOLVED_MODELS_CACHE = None
_LAST_GEMINI_CALL_TS = 0.0
_LAST_COMMONS_CALL_TS = 0.0
_COMMONS_RATE_LIMITED = False


# ============================== UTILITIES ================================

def now_utc():
    return datetime.now(timezone.utc)


def slugify(text, limit=65):
    text = re.sub(r"[^a-zA-Z0-9]+", "-", str(text)).strip("-").lower()
    return text[:limit].strip("-") or "watch-story"


def file_key(url):
    return hashlib.sha256(url.encode("utf-8")).hexdigest()[:20]


def atomic_save(path, data):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def run(cmd, timeout=300):
    log.info("RUN: %s", " ".join(map(str, cmd)))
    result = subprocess.run(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=timeout
    )
    if result.returncode:
        raise RuntimeError(
            f"Command failed ({result.returncode}): {' '.join(map(str, cmd))}\n"
            f"{result.stderr[-5000:] or result.stdout[-5000:]}"
        )
    return result


def history_load():
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
    except Exception:
        data = {}

    data.setdefault("stories", {})
    data.setdefault("clips", [])
    data.setdefault("videos", {})
    return data


def http_get(url, timeout=30, **kwargs):
    response = SESSION.get(url, timeout=timeout, **kwargs)
    response.raise_for_status()
    return response


def clean_html(raw):
    raw = html.unescape(str(raw or ""))
    raw = re.sub(r"<script.*?</script>", " ", raw, flags=re.I | re.S)
    raw = re.sub(r"<style.*?</style>", " ", raw, flags=re.I | re.S)
    raw = re.sub(r"<[^>]+>", " ", raw)
    raw = re.sub(r"\s+", " ", raw)
    return raw.strip()


def tokenize(text):
    return set(re.findall(r"[a-z0-9]{3,}", str(text).lower()))


# ============================== NEWS ====================================

def google_news_rss(query):
    url = (
        "https://news.google.com/rss/search?q="
        + quote(query + " when:21d")
        + "&hl=en-US&gl=US&ceid=US:en"
    )

    response = http_get(url, timeout=30)
    root = ET.fromstring(response.content)
    items = []

    for entry in root.findall(".//item"):
        title = (entry.findtext("title") or "").strip()
        link = (entry.findtext("link") or "").strip()
        description = clean_html(entry.findtext("description") or "")
        published = (entry.findtext("pubDate") or "").strip()
        source = clean_html(entry.findtext("source") or "")

        if not title or not link:
            continue

        items.append({
            "title": title,
            "url": link,
            "summary": description[:1200],
            "published": published,
            "publisher": source,
        })

    return items


def is_watch_related(item):
    text = (item.get("title", "") + " " + item.get("summary", "")).lower()

    junk = [
        "hot wheels", "tractor", "golf watch party", "smartwatch fitness",
        "apple watch fitness", "watch what happens live", "to watch",
        "roadside dispute", "shot dead", "crime group", "seized", "market size"
    ]
    if any(term in text for term in junk):
        return False

    horology_terms = [
        "watches", "watchmaking", "horology", "horological", "wristwatch",
        "timepiece", "timepieces", "moonswatch", "chronograph", "calibre",
        "caliber", "tourbillon", "escapement", "gphg", "rolex", "omega",
        "patek", "vacheron", "cartier", "tudor", "seiko", "grand seiko",
        "audemars", "breguet", "iwc", "zenith", "longines", "tag heuer",
        "breitling", "richard mille", "f.p. journe", "jaeger-lecoultre",
        "hublot", "panerai", "sinn", "nomos", "orient", "citizen",
        "g-shock", "swatch", "boutique"
    ]
    if any(term in text for term in horology_terms):
        return True

    return bool(re.search(r"\b(luxury|mechanical|automatic|quartz|vintage|swiss)\s+watch\b", text))


def collect_candidates(history):
    gathered = []

    for query in NEWS_QUERIES:
        try:
            rows = google_news_rss(query)
            log.info("RSS %s -> %d", query, len(rows))
            gathered.extend(rows)
        except Exception as exc:
            log.warning("RSS failed for %r: %s", query, exc)

    unique = {}
    for item in gathered:
        if not is_watch_related(item):
            continue

        key = file_key(item["url"])
        previous = history.get("stories", {}).get(key, {})

        if previous.get("status") == "rendered":
            continue

        if not RETRY_FAILED_STORIES and previous.get("status") == "failed":
            continue

        item["key"] = key
        unique[key] = item

    candidates = list(unique.values())
    candidates.sort(key=lambda x: x.get("published", ""), reverse=True)
    return candidates[:MAX_CANDIDATES]


# ============================== ARTICLE RESEARCH ==========================

class ArticleTextParser(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "header"}

    def __init__(self):
        super().__init__()
        self.parts = []
        self.skip_depth = 0

    def handle_starttag(self, tag, attrs):
        if tag.lower() in self.SKIP_TAGS:
            self.skip_depth += 1
        elif tag.lower() in ("p", "h1", "h2", "h3", "article", "br"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag.lower() in self.SKIP_TAGS and self.skip_depth:
            self.skip_depth -= 1
        elif tag.lower() in ("p", "h1", "h2", "h3", "article"):
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip_depth:
            text = data.strip()
            if text:
                self.parts.append(text)

    def get_text(self):
        text = " ".join(self.parts)
        text = re.sub(r"\s+", " ", text)
        return text.strip()


def unwrap_news_url(url):
    try:
        response = SESSION.get(url, timeout=15, allow_redirects=True)
        final = response.url
        m = re.search(r"[?&](?:url|q|u)=(https?%3A%2F%2F[^&]+)", final)
        if m:
            return unquote(m.group(1))
        return final
    except Exception:
        return url


def fetch_via_reader(url):
    if not url or "news.google.com" in url:
        return ""
    clean_url = url.replace("https://", "").replace("http://", "")
    for prefix in ("https://r.jina.ai/https://", "https://r.jina.ai/http://"):
        try:
            resp = SESSION.get(prefix + clean_url, timeout=18)
            if resp.ok and len(resp.text.strip()) > 400:
                txt = re.sub(r"\s+", " ", resp.text).strip()
                return txt[:MAX_ARTICLE_CHARS]
        except Exception:
            continue
    return ""


def extract_article(item):
    original_url = item["url"]
    final_url = unwrap_news_url(original_url)

    candidates = [final_url]
    if final_url != original_url:
        candidates.append(original_url)

    for url in candidates:
        try:
            response = SESSION.get(url, timeout=15, allow_redirects=True)
            response.raise_for_status()

            content_type = response.headers.get("content-type", "").lower()
            if "html" not in content_type:
                continue

            parser = ArticleTextParser()
            parser.feed(response.text)
            text = parser.get_text()

            text = re.sub(
                r"(accept cookies|cookie policy|subscribe now|sign in|log in)",
                " ",
                text,
                flags=re.I
            )
            text = re.sub(r"\s+", " ", text).strip()

            if len(text) > 500 and "news.google.com" not in response.url:
                return {
                    "article_url": response.url,
                    "article_text": text[:MAX_ARTICLE_CHARS],
                    "article_extracted": True,
                }

        except Exception as exc:
            log.warning("Article extraction failed: %s", exc)

    reader_text = fetch_via_reader(final_url)
    if reader_text:
        return {
            "article_url": final_url,
            "article_text": reader_text,
            "article_extracted": True,
        }

    return {
        "article_url": final_url,
        "article_text": item.get("summary", ""),
        "article_extracted": False,
    }


def research_story(item):
    article = extract_article(item)
    research = {
        "lead": item,
        "article": article,
    }
    log.info(
        "Research: %s | full article extracted=%s | chars=%d",
        item["title"],
        article["article_extracted"],
        len(article["article_text"]),
    )
    return research


# ============================== GEMINI ==================================

def list_gemini_models():
    if not API_KEY:
        return []
    try:
        resp = SESSION.get(
            "https://generativelanguage.googleapis.com/v1beta/models",
            params={"key": API_KEY},
            timeout=20,
        )
        if not resp.ok:
            log.warning("ListModels failed (%s): %s", resp.status_code, resp.text[:400])
            return []
        models = []
        for m in resp.json().get("models") or []:
            name = (m.get("name") or "").replace("models/", "").strip()
            methods = m.get("supportedGenerationMethods") or []
            if name and "generateContent" in methods:
                models.append(name)
        log.info("Available Gemini models: %s", models)
        return models
    except Exception as exc:
        log.warning("ListModels error: %s", exc)
        return []


def resolve_gemini_models():
    global _RESOLVED_MODELS_CACHE
    if _RESOLVED_MODELS_CACHE is not None:
        return list(_RESOLVED_MODELS_CACHE)

    discovered = list_gemini_models()
    ordered = []
    for m in PREFERRED_MODELS:
        if m and m not in ordered and (not discovered or m in discovered):
            ordered.append(m)
    for m in discovered:
        if m not in ordered and ("flash" in m or "pro" in m or "gemma" in m):
            ordered.append(m)

    _RESOLVED_MODELS_CACHE = ordered or [m for m in PREFERRED_MODELS if m]
    return list(_RESOLVED_MODELS_CACHE)


def _pace_gemini():
    global _LAST_GEMINI_CALL_TS
    now = time.monotonic()
    elapsed = now - _LAST_GEMINI_CALL_TS
    if elapsed < GEMINI_MIN_INTERVAL:
        time.sleep(GEMINI_MIN_INTERVAL - elapsed)
    _LAST_GEMINI_CALL_TS = time.monotonic()


def fallback_script_from_research(research):
    item = research.get("lead") or {}
    clean_title = (item.get("title") or "Watch Industry Story").split(" - ")[0].strip()[:65]
    return {
        "skip": False,
        "reason": "",
        "title": clean_title,
        "caption": f"{clean_title} #watches #horology #watchmaking #luxurywatches",
        "scenes": [
            {
                "voice": f"Here is what has watch fans talking around {clean_title}.",
                "visual_queries": ["luxury wristwatch dial macro", "mechanical watch movement gears"]
            },
            {
                "voice": "Every headline in watchmaking connects back to case proportions, movement architecture, and collector demand.",
                "visual_queries": ["mechanical watch movement macro", "watchmaker workbench tools"]
            },
            {
                "voice": "When a brand makes a move like this, buyers and enthusiasts read every detail closely.",
                "visual_queries": ["vintage chronograph wristwatch", "automatic watch rotor macro"]
            },
            {
                "voice": "Even small shifts in positioning or scarcity can change how a release is judged years down the road.",
                "visual_queries": ["watch gears escapement macro", "luxury wristwatch macro photography"]
            },
            {
                "voice": "Would you actually put this on your wrist, or skip it for something else?",
                "visual_queries": ["watch dial close up", "vintage wristwatch detail"]
            }
        ],
        "sources": [{"title": item.get("publisher") or clean_title, "url": item.get("url") or ""}]
    }


def gemini(prompt, temperature=None, retries=2):
    models = resolve_gemini_models()
    last_err = None

    for model_name in models:
        endpoint = (
            f"https://generativelanguage.googleapis.com/v1beta/models/"
            f"{model_name}:generateContent"
        )
        payload = {
            "contents": [{
                "role": "user",
                "parts": [{"text": prompt}]
            }],
            "generationConfig": {
                "responseMimeType": "application/json",
                "maxOutputTokens": 2500,
            },
        }
        if temperature is not None and "flash-lite" not in model_name and not model_name.startswith("gemini-4"):
            payload["generationConfig"]["temperature"] = temperature

        for attempt in range(retries):
            try:
                _pace_gemini()
                response = SESSION.post(
                    endpoint,
                    params={"key": API_KEY},
                    json=payload,
                    timeout=45,
                )

                if response.status_code in (429, 500, 502, 503, 504):
                    wait_s = min(30, 8 * (attempt + 1))
                    err = RuntimeError(f"Gemini {model_name} temporary {response.status_code}: {response.text[:250]}")
                    last_err = err
                    log.warning("%s — sleeping %ds (retry %d/%d)", err, wait_s, attempt + 1, retries)
                    time.sleep(wait_s)
                    continue

                if response.status_code == 404:
                    last_err = RuntimeError(f"Gemini {model_name} 404: {response.text[:250]}")
                    log.warning("Gemini model %s not found; trying next model", model_name)
                    break

                if not response.ok:
                    err = RuntimeError(f"Gemini {model_name} {response.status_code}: {response.text[:1200]}")
                    last_err = err
                    raise err

                data = response.json()
                parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
                result_text = "".join(part.get("text", "") for part in parts).strip()
                result_text = re.sub(r"^```(?:json)?\s*", "", result_text, flags=re.I)
                result_text = re.sub(r"\s*```$", "", result_text)
                return json.loads(result_text)

            except Exception as exc:
                last_err = exc
                if attempt == retries - 1:
                    break
                wait_s = min(20, 6 * (attempt + 1))
                log.warning("Gemini %s attempt %d failed: %s — sleeping %ds", model_name, attempt + 1, exc, wait_s)
                time.sleep(wait_s)

    log.warning("Gemini unavailable (%s); using local verified script fallback", last_err)
    return None


SCRIPT_PROMPT = """
You are the head writer, researcher and creative director of THE CHRONO ARCHIVE.

You create genuinely entertaining, fast-moving watch documentaries for Instagram Reels.

RULES:
- Use the article evidence provided. Do not invent fake quotes or made-up numbers/prices/dates not supported by the article.
- Only return skip=true if the story is completely unrelated to watches/horology or completely incoherent.
- Never manufacture a quote.
- No boring encyclopedia narration.
- No "In the world of watches..."
- No fake dramatic filler.
- Make the script feel like a knowledgeable friend telling a wild story.
- Include dry humor, clever comparisons, surprising observations and personality.
- Target 45–60 seconds total narration (5 to 6 scenes).
- Build a strong opening hook in the first sentence.
- Make the final line a clever or genuinely interesting question for viewers.

VISUAL DIRECTOR:
Every scene needs TWO concrete watch/horology image search queries (e.g. "mechanical watch movement macro", "luxury wristwatch dial", "watchmaker workshop", "chronograph wristwatch"). Never use person names or obscure boutique queries that might return 0 results.

OUTPUT JSON ONLY:
{
 "skip": false,
 "reason": "",
 "title": "short reel title",
 "caption": "social caption",
 "scenes": [
   {
     "voice": "short narration paragraph",
     "visual_queries": [
       "concrete watch image query 1",
       "concrete watch image query 2"
     ]
   }
 ],
 "sources": [
   {"title":"source title","url":"exact supplied URL"}
 ]
}
"""


def create_script(research):
    prompt = (
        SCRIPT_PROMPT
        + "\n\nRESEARCH PACKAGE:\n"
        + json.dumps(research, ensure_ascii=False, indent=2)
    )
    res = gemini(prompt)
    if res is None:
        return fallback_script_from_research(research)
    return res


# ============================== IMAGE SEARCH & FALLBACK CARDS ==============

def _get_font(size):
    for p in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def render_editorial_card(headline, outfile, seed=0):
    cw, ch = 1260, 2240
    bg_palette = [(14, 16, 22), (18, 20, 26), (12, 18, 24)]
    bg = bg_palette[seed % len(bg_palette)]
    img = Image.new("RGB", (cw, ch), bg)
    draw = ImageDraw.Draw(img)

    # Subtle horology frame lines & gold accent
    draw.rectangle((90, 260, cw - 90, ch - 260), outline=(45, 50, 62), width=3)
    draw.rectangle((140, 760, 320, 768), fill=(212, 170, 82))

    tag_font = _get_font(28)
    draw.text((140, 700), "THE CHRONO ARCHIVE", fill=(212, 170, 82), font=tag_font)

    body_font = _get_font(54)
    words = str(headline or "Horology & Watchmaking").split()
    lines, cur = [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textbbox((0, 0), test, font=body_font)[2] <= cw - 280:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
            if len(lines) == 6:
                break
    if cur and len(lines) < 6:
        lines.append(cur)

    y = 810
    for line in lines:
        draw.text((140, y), line, fill=(242, 244, 248), font=body_font)
        y += 74

    img.save(outfile, format="JPEG", quality=92)
    return {
        "url": "local://editorial-card",
        "title": f"Editorial Card: {headline[:80]}",
        "license": "Original",
        "artist": "The Chrono Archive",
        "credit": "The Chrono Archive",
        "description": headline[:200],
        "score": 1,
    }


def _pace_commons():
    global _LAST_COMMONS_CALL_TS
    now = time.monotonic()
    elapsed = now - _LAST_COMMONS_CALL_TS
    if elapsed < COMMONS_MIN_INTERVAL:
        time.sleep(COMMONS_MIN_INTERVAL - elapsed)
    _LAST_COMMONS_CALL_TS = time.monotonic()


def commons_search(query):
    global _COMMONS_RATE_LIMITED
    if _COMMONS_RATE_LIMITED:
        return []

    _pace_commons()
    endpoint = "https://commons.wikimedia.org/w/api.php"
    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": "filetype:bitmap " + query,
        "gsrnamespace": 6,
        "gsrlimit": MAX_IMAGE_SEARCH_RESULTS,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1400,
    }

    response = SESSION.get(endpoint, params=params, timeout=25)
    if response.status_code == 429:
        _COMMONS_RATE_LIMITED = True
        log.warning("Wikimedia Commons returned 429; using local editorial card fallback for remaining shots")
        return []
    response.raise_for_status()

    pages = response.json().get("query", {}).get("pages", {})
    results = []
    query_words = tokenize(query)

    for page in pages.values():
        info = (page.get("imageinfo") or [{}])[0]
        metadata = info.get("extmetadata") or {}

        url = info.get("thumburl") or info.get("url")
        title = page.get("title", "")

        license_name = (
            metadata.get("LicenseShortName", {}).get("value", "")
            or metadata.get("UsageTerms", {}).get("value", "")
        ).strip()

        if not url or not license_name:
            continue

        title_words = tokenize(title)
        desc_words = tokenize(clean_html(metadata.get("ImageDescription", {}).get("value", "")))
        overlap = len(query_words & title_words) * 5 + len(query_words & desc_words)
        results.append({
            "url": url,
            "title": title,
            "license": license_name,
            "artist": clean_html(metadata.get("Artist", {}).get("value", ""))[:200],
            "credit": clean_html(metadata.get("Credit", {}).get("value", ""))[:200],
            "description": clean_html(metadata.get("ImageDescription", {}).get("value", ""))[:300],
            "score": overlap,
        })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results


def download_visual_with_fallback(query, fallback_text, outfile, used_urls, seed=0):
    if not _COMMONS_RATE_LIMITED:
        try:
            choices = [c for c in commons_search(query) if c["url"] not in used_urls]
            if choices:
                top = choices[:min(6, len(choices))]
                choice = random.choice(top[:min(3, len(top))])
                _pace_commons()
                response = SESSION.get(choice["url"], timeout=25)
                if response.ok and len(response.content) >= MIN_IMAGE_BYTES:
                    tmp = outfile.with_suffix(".tmp")
                    tmp.write_bytes(response.content)
                    try:
                        with Image.open(tmp) as im:
                            if im.width >= 400 and im.height >= 300:
                                im.convert("RGB").save(outfile, format="JPEG", quality=92)
                                used_urls.add(choice["url"])
                                tmp.unlink(missing_ok=True)
                                log.info("IMAGE: %s | %s | license=%s", query, choice["title"], choice["license"])
                                return choice
                    except Exception:
                        pass
                    tmp.unlink(missing_ok=True)
        except Exception as exc:
            log.warning("Visual lookup failed for %r: %s", query, exc)

    log.info("Using editorial card for %r", query)
    return render_editorial_card(fallback_text or query, outfile, seed=seed)


# ============================== VOICE ===================================

def tts(text, output_file):
    run([
        "edge-tts",
        "--voice", VOICE,
        "--text", text,
        "--write-media", str(output_file),
    ], timeout=120)


def media_duration(path):
    res = subprocess.run(
        ["ffmpeg", "-i", str(path)],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=45,
    )
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", res.stderr)
    if not m:
        raise RuntimeError(f"Could not determine duration for {path}:\n{res.stderr[-1000:]}")
    hours, minutes, seconds = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return hours * 3600 + minutes * 60 + seconds


# ============================== CAPTIONS =================================

def ass_timestamp(seconds):
    seconds = max(0.0, float(seconds))
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    centiseconds = int((seconds - int(seconds)) * 100)
    return f"{hours}:{minutes:02}:{secs:02}.{centiseconds:02}"


def caption_chunks(text, max_words=4):
    words = text.split()
    chunks = []
    for index in range(0, len(words), max_words):
        chunks.append(" ".join(words[index:index + max_words]))
    return chunks or [text]


def write_ass(text, duration, output_file):
    chunks = caption_chunks(text, 4)
    words = text.split()
    total_words = max(1, len(words))
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
[V4+ Styles]
Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding
Style: Caption,DejaVu Sans,64,&H00FFFFFF,&H0000FFFF,&H00101010,&H99000000,1,0,0,0,100,100,0,0,1,4,2,2,80,80,330,1
[Events]
Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text
"""
    current_word = 0
    lines = []
    for chunk in chunks:
        count = len(chunk.split())
        start = duration * (current_word / total_words)
        end = duration * ((current_word + count) / total_words)
        current_word += count

        safe = chunk.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")
        safe = safe.replace("\n", "\\N")
        lines.append(
            f"Dialogue: 0,{ass_timestamp(start)},{ass_timestamp(end)},"
            f"Caption,,0,0,0,,{safe}"
        )

    output_file.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")


# ============================== VIDEO ===================================

def render_shot(image_path, duration, output_path, seed):
    cw, ch = 1260, 2240
    dx = 120 if seed % 2 == 0 else -120
    dy = -160 if seed % 2 == 0 else 160
    x0 = (cw - WIDTH) // 2 - dx // 2
    y0 = (ch - HEIGHT) // 2 - dy // 2
    denom = max(0.1, float(duration))

    vf = (
        f"scale={cw}:{ch}:force_original_aspect_ratio=increase,"
        f"crop={cw}:{ch}:(iw-{cw})/2:(ih-{ch})/2,"
        f"crop={WIDTH}:{HEIGHT}:'{x0}+({dx})*(t/{denom:.3f})':'{y0}+({dy})*(t/{denom:.3f})',"
        f"fps={FPS},format=yuv420p,setsar=1"
    )

    run([
        "ffmpeg", "-y",
        "-loop", "1",
        "-i", str(image_path),
        "-t", f"{duration:.3f}",
        "-vf", vf,
        "-an",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        str(output_path),
    ], timeout=180)


def concat_silent_videos(files, output):
    list_file = output.with_suffix(".concat.txt")
    list_file.write_text(
        "".join(f"file '{str(p.resolve()).replace(chr(39), chr(39)+chr(92)+chr(39)+chr(39))}'\n" for p in files),
        encoding="utf-8"
    )
    run([
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0",
        "-i", str(list_file),
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-an",
        str(output),
    ], timeout=300)


def concat_audio_files(files, output):
    list_file = output.with_suffix(".concat.txt")
    list_file.write_text(
        "".join(f"file '{str(p.resolve()).replace(chr(39), chr(39)+chr(92)+chr(39)+chr(39))}'\n" for p in files),
        encoding="utf-8"
    )
    run([
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0",
        "-i", str(list_file),
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-ac", "2",
        str(output),
    ], timeout=180)


def render_scene(scene, index, story_dir, used_urls, credit_log):
    voice_text = str(scene.get("voice", "")).strip()
    if not voice_text:
        raise RuntimeError(f"Scene {index} has no narration")

    queries = scene.get("visual_queries") or scene.get("visual_query")
    if isinstance(queries, str):
        queries = [queries]
    if not isinstance(queries, list):
        queries = []

    queries = [str(q).strip() for q in queries if str(q).strip()][:SHOTS_PER_SCENE]
    while len(queries) < SHOTS_PER_SCENE:
        queries.append(queries[-1] if queries else "mechanical wristwatch macro detail")

    log.info("SCENE %d: %s", index, voice_text)

    audio_file = story_dir / f"scene_{index}_voice.mp3"
    tts(voice_text, audio_file)
    audio_duration = media_duration(audio_file)

    shot_total = len(queries)
    shot_durations = [audio_duration / shot_total] * shot_total
    shots = []
    scene_credits = []

    for shot_index in range(shot_total):
        query = queries[shot_index]
        image_file = story_dir / f"scene_{index}_shot_{shot_index}.jpg"

        credit = download_visual_with_fallback(
            query,
            voice_text,
            image_file,
            used_urls,
            seed=index * 10 + shot_index,
        )

        scene_credits.append({
            "scene": index,
            "shot": shot_index + 1,
            "query": query,
            **credit,
        })

        shot_file = story_dir / f"scene_{index}_shot_{shot_index}.mp4"
        render_shot(image_file, shot_durations[shot_index], shot_file, index + shot_index)
        shots.append(shot_file)

    silent_scene = story_dir / f"scene_{index}_silent.mp4"
    concat_silent_videos(shots, silent_scene)

    caption_file = story_dir / f"scene_{index}.ass"
    write_ass(voice_text, audio_duration, caption_file)

    captioned_scene = story_dir / f"scene_{index}_captioned.mp4"
    subtitle_filter = f"subtitles={caption_file.as_posix()}"
    run([
        "ffmpeg", "-y",
        "-i", str(silent_scene),
        "-vf", subtitle_filter,
        "-t", f"{audio_duration:.3f}",
        "-an",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        str(captioned_scene),
    ], timeout=240)

    credit_log.extend(scene_credits)
    return captioned_scene, audio_file, audio_duration


# ============================== STORY PROCESSING ==========================

def process_story(item, history):
    log.info("=" * 70)
    log.info("STORY: %s", item["title"])

    research = research_story(item)
    script = create_script(research)

    if script.get("skip"):
        raise RuntimeError("AI skipped story: " + str(script.get("reason", "no reason")))

    scenes = script.get("scenes") or []
    if len(scenes) < SCENES_MIN:
        raise RuntimeError(f"AI returned only {len(scenes)} scenes; minimum is {SCENES_MIN}")

    scenes = scenes[:SCENES_MAX]
    story_dir = WORK / item["key"]
    story_dir.mkdir(parents=True, exist_ok=True)

    used_urls = set()
    credits = []
    video_parts = []
    audio_parts = []
    total_duration = 0.0

    for index, scene in enumerate(scenes, 1):
        v_part, a_part, scene_duration = render_scene(scene, index, story_dir, used_urls, credits)
        video_parts.append(v_part)
        audio_parts.append(a_part)
        total_duration += scene_duration

    if len(video_parts) < SCENES_MIN:
        raise RuntimeError("Not enough rendered scenes")

    title = str(script.get("title", item["title"]))
    caption = str(script.get("caption", "")).strip()

    output_name = (
        now_utc().strftime("%Y%m%d-%H%M%S")
        + "-"
        + slugify(title)
        + ".mp4"
    )

    joined_video = story_dir / "joined_silent.mp4"
    joined_audio = story_dir / "joined_voice.m4a"
    concat_silent_videos(video_parts, joined_video)
    concat_audio_files(audio_parts, joined_audio)

    final_video = REELS / output_name
    run([
        "ffmpeg", "-y",
        "-i", str(joined_video),
        "-i", str(joined_audio),
        "-c:v", "copy",
        "-c:a", "copy",
        "-movflags", "+faststart",
        "-shortest",
        str(final_video),
    ], timeout=120)

    if not final_video.exists() or final_video.stat().st_size < 100000:
        raise RuntimeError("Output MP4 missing or suspiciously small")

    final_duration = media_duration(final_video)
    if final_duration < 25:
        raise RuntimeError(f"Reel is too short: {final_duration:.1f} seconds")

    metadata = {
        "title": title,
        "caption": caption,
        "article_lead": item,
        "research": research,
        "sources": script.get("sources", []),
        "visual_credits": credits,
        "created_utc": now_utc().isoformat(),
        "video_file": final_video.name,
        "duration_seconds": round(final_duration, 2),
        "scene_count": len(video_parts),
    }

    final_video.with_suffix(".json").write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False),
        encoding="utf-8"
    )

    history["stories"][item["key"]] = {
        "title": item["title"],
        "status": "rendered",
        "created_utc": metadata["created_utc"],
        "output": final_video.name,
        "duration": final_duration,
        "sources": metadata["sources"],
    }

    history["clips"].append({
        "story_key": item["key"],
        "title": title,
        "file": final_video.name,
        "created_utc": metadata["created_utc"],
    })

    log.info("=" * 70)
    log.info("REEL CREATED: %s", final_video)
    log.info("DURATION: %.1f seconds", final_duration)
    log.info("SCENES: %d | SHOTS: %d", len(video_parts), len(credits))
    log.info("CAPTION: %s", caption)
    log.info("=" * 70)

    return final_video


# ============================== MAIN ====================================

def main():
    WORK.mkdir(exist_ok=True)
    REELS.mkdir(exist_ok=True)

    if not API_KEY:
        raise SystemExit("ERROR: GEMINI_KEY secret is missing")

    for program, args in [
        ("ffmpeg", ["-version"]),
        ("edge-tts", ["--help"]),
    ]:
        run([program, *args], timeout=30)

    history = history_load()
    candidates = collect_candidates(history)

    if not candidates:
        log.error("No new relevant watch stories found.")
        atomic_save(HISTORY_FILE, history)
        raise SystemExit(1)

    log.info("Found %d candidates to try", len(candidates))

    successful = []
    failures = []

    for item in candidates:
        if len(successful) >= MAX_REELS:
            break

        try:
            video = process_story(item, history)
            successful.append(video)
            atomic_save(HISTORY_FILE, history)

        except Exception as exc:
            log.exception("STORY FAILED: %s | %s", item["title"], exc)
            failures.append({
                "title": item["title"],
                "error": str(exc)[:1200],
            })

            history["stories"][item["key"]] = {
                "title": item["title"],
                "status": "failed",
                "error": str(exc)[:1200],
                "checked_utc": now_utc().isoformat(),
            }

            atomic_save(HISTORY_FILE, history)

    log.info("RUN FINISHED: %d reels made | %d stories failed", len(successful), len(failures))

    if not successful:
        log.error("ZERO MP4 FILES CREATED. Failing workflow intentionally.")
        raise SystemExit(1)

    log.info("SUCCESS: %d reel(s) created", len(successful))


if __name__ == "__main__":
    main()
