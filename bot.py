"""
THE CHRONO ARCHIVE — Research-First Horology Documentary Reels Bot
====================================================================
Discovers real horology stories online (RSS feeds with pubDate parsing, Reddit
watch communities with external-article fetching, and Wikipedia), checks actual
claim/entity overlap before marking stories corroborated, scores freshness +
narrative potential + novelty, uses an AI Scriptwriter + AI Scene Editor (with
fact-grounded deterministic fallbacks), tracks cross-run media history +
licensing/attribution metadata, renders stable 1080x1920 @ 30fps straight-cut
video with human-paced Edge TTS + optional local music, enforces a pre-publish
safety gate, and publishes via Instagram Graph API with fresh-container retries.

Free Tier & API Honesty Notes:
- RSS feeds, Reddit public JSON endpoints, and Wikipedia REST/Action APIs are
  free and require no paid API keys, though sites may rate-limit, block user-agents,
  or time out—handled with bounded retries and Retry-After awareness.
- Pexels API (PEXELS_API_KEY) and Pixabay API (PIXABAY_API_KEY) have free tiers
  with rate limits; Wikimedia Commons is free without an API key.
- Edge TTS (edge-tts) is free via Microsoft Edge's public speech service;
  subject to occasional network/rate hiccups.
- Optional GEMINI_KEY / GH_MODELS_TOKEN can power the AI Scriptwriter & Scene
  Editor if configured on free tiers, never required.
- Music: Optional local files in MUSIC_DIR (default: assets/music). No synthesized
  bass drone is generated; if no music file exists, voiceover runs cleanly.

Environment Variables:
- IG_USER_ID           : Instagram Professional/Creator account ID (required unless DRY_RUN=true)
- IG_TOKEN             : Instagram / Meta Graph API access token (required unless DRY_RUN=true)
- PEXELS_API_KEY       : Optional free Pexels API key for stock video footage
- PIXABAY_API_KEY      : Optional free Pixabay API key for stock video footage
- TOPIC                : Optional explicit topic override
- GRAPH_VERSION        : Meta Graph API version (default: "v24.0")
- VOICE_NAME           : Edge TTS voice (default: "en-US-AndrewNeural")
- DRY_RUN              : "true"/"1"/"yes" to render and validate without publishing to Instagram
- OUTPUT_PATH          : Output MP4 path (default: "output_reel.mp4")
- MUSIC_DIR            : Optional directory with royalty-free local music files (default: "assets/music")
- HISTORY_FILE         : JSON file tracking seen stories, subjects, and used media (default: "work/archive_history.json")
- GEMINI_KEY           : Optional Gemini API key (free tier if available; never required)
- GH_MODELS_TOKEN      : Optional GitHub Models token (free tier if available; never required)
"""

from __future__ import annotations

import asyncio
import email.utils
import hashlib
import html
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import edge_tts
import requests
from PIL import Image, ImageDraw, ImageFont

# ==============================================================================
# CONFIGURATION
# ==============================================================================

W, H = 1080, 1920
FPS = 30
MAX_TOTAL_RUNTIME_SEC = 540  # Strict 9-minute cap inside 10-minute target
MAX_REEL_DURATION_SEC = 52.0

IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "").strip()
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "").strip()
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
GH_MODELS_TOKEN = os.getenv("GH_MODELS_TOKEN", "").strip()

EXPLICIT_TOPIC = os.getenv("TOPIC", "").strip()
GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v24.0").strip()
VOICE_NAME = os.getenv("VOICE_NAME", "en-US-AndrewNeural").strip()
DRY_RUN = os.getenv("DRY_RUN", "").strip().lower() in ("1", "true", "yes", "on")

OUTPUT_PATH = Path(os.getenv("OUTPUT_PATH", "output_reel.mp4").strip())
MUSIC_DIR = Path(os.getenv("MUSIC_DIR", "assets/music").strip())
HISTORY_FILE = Path(os.getenv("HISTORY_FILE", "work/archive_history.json").strip())

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ChronoArchiveBot/7.2; +https://github.com/17rajveersinghlamba-maker/watch-reels-bot)",
    "Accept": "text/html,application/xhtml+xml,application/xml,application/json;q=0.9,*/*;q=0.8",
}

HOROLOGY_RSS_FEEDS = [
    "https://www.hodinkee.com/articles/rss.xml",
    "https://wornandwound.com/feed/",
    "https://www.ablogtowatch.com/feed/",
    "https://monochrome-watches.com/feed/",
    "https://www.fratellowatches.com/feed/",
    "https://quillandpad.com/feed/",
    "https://www.gearpatrol.com/watches/feed/",
]

REDDIT_WATCH_FEEDS = [
    "https://www.reddit.com/r/Watches/new.json?limit=20",
    "https://www.reddit.com/r/Watches/top.json?t=week&limit=20",
    "https://www.reddit.com/r/horology/top.json?t=month&limit=20",
    "https://www.reddit.com/r/watchmaking/hot.json?limit=15",
]

ROTATING_HISTORICAL_POOL: list[dict[str, Any]] = [
    {
        "title": "How the 1969 Quartz Astron Reshaped Mechanical Watchmaking",
        "url": "https://en.wikipedia.org/wiki/Quartz_crisis",
        "source_name": "Wikipedia / Horological History",
        "arc": "mistake",
        "published_ts": None,
        "body": (
            "On December 25, 1969, Seiko unveiled the Quartz Astron 35SQ in Tokyo, putting battery-driven "
            "quartz precision within roughly five seconds a month on the wrist. Cheap electronic movements "
            "through the 1970s squeezed traditional Swiss factories, forcing closures and mergers. Yet "
            "surviving mechanical makers leaned into hand-finishing, complications, and enduring craft "
            "rather than trying to out-tick a quartz crystal."
        ),
        "facts": [
            "Seiko introduced the Quartz Astron 35SQ on December 25, 1969, accurate to roughly five seconds per month.",
            "Lower-cost quartz watches in the 1970s forced many traditional Swiss watchmakers to consolidate or shut down.",
            "Remaining mechanical brands pivoted toward finishing, complications, and long-term craft instead of raw timekeeping speed.",
        ],
    },
    {
        "title": "Why George Daniels Built the Co-Axial Escapement",
        "url": "https://en.wikipedia.org/wiki/Co-axial_escapement",
        "source_name": "Wikipedia / Horological History",
        "arc": "invention",
        "published_ts": None,
        "body": (
            "Traditional Swiss lever escapements rely on sliding friction and lubrication, which degrades "
            "accuracy over time as oil thickens or migrates. Watchmaker George Daniels invented the "
            "co-axial escapement in the 1970s to reduce sliding friction at the impulse surfaces, "
            "later partnering with Omega so industrial production could scale it."
        ),
        "facts": [
            "George Daniels invented the co-axial escapement in the 1970s to cut sliding friction in mechanical movements.",
            "Traditional lever escapements depend on careful lubrication that can lose consistency as oils age.",
            "Omega adopted and industrialized the co-axial architecture after years of development with Daniels.",
        ],
    },
    {
        "title": "The 1969 Chronomatic Race and Automatic Chronographs",
        "url": "https://en.wikipedia.org/wiki/Chronomatic",
        "source_name": "Wikipedia / Horological History",
        "arc": "gamble",
        "published_ts": None,
        "body": (
            "In 1969, rival watchmaking camps raced to bring self-winding chronographs to market. "
            "Heuer, Breitling, Hamilton-Buren, and Dubois-Depraz teamed up on Project 99 / Chronomatic "
            "with a micro-rotor layout, while Zenith worked on the high-frequency El Primero and Seiko "
            "pursued its own automatic column-wheel chronograph."
        ),
        "facts": [
            "In 1969, multiple watch groups competed to launch the first automatic chronograph wristwatches.",
            "Project 99 brought together Heuer, Breitling, Hamilton-Buren, and Dubois-Depraz using a micro-rotor design.",
            "Zenith's El Primero and Seiko's automatic chronograph emerged in the same pivotal 1969 era.",
        ],
    },
]

BANNED_PHRASES = [
    "here are three things",
    "point number one",
    "let's dive into",
    "in conclusion",
    "here is the real engineering behind",
    "save this for your next rabbit hole",
    "in today's video",
    "welcome back to",
    "without further ado",
    "at the end of the day",
    "there's a story behind",
    "that sounds too weird to be real",
    "funny how a tiny mechanical or historical twist",
]

BLOCKED_VISUAL_TERMS = {
    "phonograph", "gramophone", "horn", "speaker", "record player", "vinyl",
    "radio", "television", "car", "automobile", "truck", "airplane", "train",
    "portrait", "person standing", "man standing", "woman standing", "selfie",
    "microphone", "guitar", "piano", "drum",
}

HOROLOGY_MEDIA_TERMS = {
    "watch", "watches", "wristwatch", "timepiece", "horology", "chronograph",
    "movement", "calibre", "caliber", "gear", "gears", "escapement",
    "balance", "hairspring", "dial", "bezel", "crown", "bracelet", "strap",
    "watchmaker", "clockwork", "pocket watch",
}

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "have", "has", "had",
    "were", "was", "are", "but", "not", "you", "your", "they", "their", "them",
    "into", "about", "after", "before", "over", "under", "more", "most", "some",
    "such", "only", "very", "just", "than", "then", "when", "what", "which",
    "who", "how", "why", "can", "will", "would", "could", "should", "been",
    "being", "also", "even", "still", "one", "two", "three", "four", "five",
    "watch", "watches", "horology", "time", "year", "years", "new", "first",
}


# ==============================================================================
# DATA MODELS
# ==============================================================================

@dataclass
class CandidateStory:
    title: str
    url: str
    source_name: str
    snippet: str = ""
    full_text: str = ""
    published_ts: float | None = None
    corroborated: bool = False
    corroboration_note: str = ""
    verified_facts: list[str] = field(default_factory=list)
    arc: str = "invention"
    score: float = 0.0
    is_fallback: bool = False


@dataclass
class StoryScene:
    scene_num: int
    role: str
    narration: str
    visual_queries: list[str] = field(default_factory=list)
    subtle_push_in: bool = False
    audio_path: Path | None = None
    duration: float = 0.0
    words: list[tuple[str, float, float]] = field(default_factory=list)


@dataclass
class MediaAsset:
    kind: str  # "video" or "image"
    path: Path
    asset_id: str
    provider: str
    creator: str
    license_name: str
    source_page_url: str
    width: int
    height: int
    duration: float = 0.0


# ==============================================================================
# RUNTIME & SUBPROCESS HELPERS
# ==============================================================================

START_TIME = time.monotonic()


def log(msg: str) -> None:
    print(f"[{time.monotonic() - START_TIME:05.1f}s] {msg}", flush=True)


def check_budget(stage: str) -> None:
    if time.monotonic() - START_TIME > MAX_TOTAL_RUNTIME_SEC:
        raise TimeoutError(f"Runtime limit exceeded during {stage}")


def run_ffmpeg(args: list[str], timeout: int = 120) -> None:
    remaining = max(15, int(MAX_TOTAL_RUNTIME_SEC - (time.monotonic() - START_TIME)))
    subprocess.run(["ffmpeg", "-y", *args], check=True, timeout=min(timeout, remaining))


def ffprobe_json(path: Path) -> dict[str, Any]:
    out = subprocess.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        timeout=25,
    )
    return json.loads(out.decode("utf-8", errors="replace"))


def get_media_duration(path: Path) -> float:
    info = ffprobe_json(path)
    dur = info.get("format", {}).get("duration")
    if dur is not None:
        return max(0.25, float(dur))
    for st in info.get("streams", []):
        if st.get("duration") is not None:
            return max(0.25, float(st["duration"]))
    return 4.0


def get_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    paths = (
        [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
        ]
        if bold
        else [
            "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Regular.ttf",
            "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        ]
    )
    for p in paths:
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _http_get(
    url: str,
    params: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
    timeout: int = 12,
    retries: int = 2,
) -> requests.Response:
    merged = dict(HTTP_HEADERS)
    if headers:
        merged.update(headers)
    last_exc: Exception | None = None
    for attempt in range(retries + 1):
        check_budget("http_get")
        try:
            resp = requests.get(url, params=params, headers=merged, timeout=timeout)
            if resp.status_code == 429 and attempt < retries:
                ra = resp.headers.get("Retry-After", "2")
                try:
                    wait_sec = min(15.0, max(1.0, float(ra)))
                except ValueError:
                    wait_sec = 2.5
                log(f"Rate limited (429) on {urlparse(url).netloc}; sleeping {wait_sec:.1f}s...")
                time.sleep(wait_sec)
                continue
            resp.raise_for_status()
            return resp
        except Exception as exc:
            last_exc = exc
            if attempt < retries:
                time.sleep(1.0 * (attempt + 1))
    assert last_exc is not None
    raise last_exc


# ==============================================================================
# PERSISTENT HISTORY (STORIES, SUBJECTS, FALLBACK ROTATION, AND MEDIA ASSETS)
# ==============================================================================

def _story_fp(title: str, url: str) -> str:
    norm_title = re.sub(r"\W+", " ", (title or "").lower()).strip()
    norm_url = (url or "").split("?")[0].strip().lower()
    return hashlib.sha256(f"{norm_title}|{norm_url}".encode("utf-8")).hexdigest()[:16]


def _extract_subject_tokens(text: str) -> list[str]:
    tokens = [
        re.sub(r"[^a-z0-9-]", "", w.lower())
        for w in re.findall(r"[A-Za-z0-9-]{3,}", text or "")
    ]
    return [t for t in tokens if len(t) >= 3 and t not in STOPWORDS][:10]


def load_history() -> dict[str, Any]:
    default_hist: dict[str, Any] = {
        "seen_story_fps": [],
        "recent_subjects": [],
        "recent_media_ids": [],
        "fallback_index": 0,
    }
    if not HISTORY_FILE.exists():
        return default_hist
    try:
        data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return {
                "seen_story_fps": list(data.get("seen_story_fps") or []),
                "recent_subjects": list(data.get("recent_subjects") or []),
                "recent_media_ids": list(data.get("recent_media_ids") or []),
                "fallback_index": int(data.get("fallback_index") or 0),
            }
    except Exception as exc:
        log(f"Could not load archive history: {exc}")
    return default_hist


def save_history(hist: dict[str, Any]) -> None:
    try:
        HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)
        trimmed = {
            "seen_story_fps": hist.get("seen_story_fps", [])[-400:],
            "recent_subjects": hist.get("recent_subjects", [])[-120:],
            "recent_media_ids": hist.get("recent_media_ids", [])[-250:],
            "fallback_index": int(hist.get("fallback_index") or 0),
        }
        HISTORY_FILE.write_text(json.dumps(trimmed, indent=2), encoding="utf-8")
    except Exception as exc:
        log(f"Could not persist archive history: {exc}")


# ==============================================================================
# STEP 1: DISCOVER REAL STORIES (PRIORITIZING DATED NEWS & EXTERNAL ARTICLES)
# ==============================================================================

def _parse_date_to_ts(raw_date: str | float | int | None) -> float | None:
    if raw_date is None:
        return None
    if isinstance(raw_date, (int, float)):
        val = float(raw_date)
        return val if val > 1_000_000_000 else None
    s = str(raw_date).strip()
    if not s:
        return None
    try:
        dt = email.utils.parsedate_to_datetime(s)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        pass
    try:
        dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt.timestamp()
    except Exception:
        return None


def _clean_html(raw: str) -> str:
    no_scripts = re.sub(r"<(script|style|noscript)[^>]*>.*?</\1>", " ", raw or "", flags=re.S | re.I)
    txt = html.unescape(re.sub(r"<[^>]+>", " ", no_scripts))
    return re.sub(r"\s+", " ", txt).strip()


def _is_watch_story(title: str, text: str) -> bool:
    blob = f"{title} {text}".lower()
    watch_terms = [
        "watch", "watches", "horology", "chronograph", "tourbillon", "calibre",
        "caliber", "escapement", "balance wheel", "mainspring", "dial", "bezel",
        "movement", "rolex", "omega", "seiko", "grand seiko", "patek philippe",
        "audemars piguet", "cartier", "tudor", "longines", "zenith", "iwc",
        "jaeger-lecoultre", "vacheron constantin", "breitling", "casio", "g-shock",
        "moonphase", "gmt", "diver", "dive watch", "quartz", "watchmaker",
        "pocket watch", "auction", "hairspring", "crown", "lug",
    ]
    noise_terms = [
        "apple watch", "smartwatch", "fitness tracker", "smart ring",
        "giveaway", "sponsored post", "promo code", "gift guide", "best watches to buy",
    ]
    if any(n in blob for n in noise_terms) and not any(
        w in blob for w in ("calibre", "caliber", "escapement", "tourbillon", "chronograph", "watchmaker")
    ):
        return False
    return any(w in blob for w in watch_terms)


def discover_rss_stories() -> list[CandidateStory]:
    stories: list[CandidateStory] = []
    for feed_url in HOROLOGY_RSS_FEEDS:
        check_budget("rss_discovery")
        host = urlparse(feed_url).netloc
        try:
            resp = _http_get(feed_url, timeout=11, retries=1)
            root = ET.fromstring(resp.content)
            count = 0
            for elem in root.iter():
                tag = elem.tag.split("}")[-1].lower()
                if tag in ("item", "entry"):
                    title = ""
                    summary = ""
                    full_content = ""
                    link = ""
                    pub_ts: float | None = None
                    for child in elem:
                        ctag = child.tag.split("}")[-1].lower()
                        if ctag == "title" and not title:
                            title = _clean_html(child.text or "")
                        elif ctag in ("description", "summary") and not summary:
                            summary = _clean_html(child.text or "")
                        elif ctag == "encoded" and not full_content:
                            full_content = _clean_html(child.text or "")
                        elif ctag == "link" and not link:
                            link = (child.text or child.attrib.get("href") or "").strip()
                        elif ctag in ("pubdate", "published", "updated", "date") and pub_ts is None:
                            pub_ts = _parse_date_to_ts(child.text)
                    if title and link.startswith("http") and _is_watch_story(title, f"{summary} {full_content}"):
                        stories.append(
                            CandidateStory(
                                title=title[:150],
                                url=link,
                                source_name=f"RSS:{host}",
                                snippet=summary[:420],
                                full_text=full_content if len(full_content) > len(summary) else "",
                                published_ts=pub_ts,
                            )
                        )
                        count += 1
                    if count >= 6:
                        break
            log(f"RSS {host}: found {count} stories.")
        except Exception as exc:
            log(f"RSS {host} skipped: {exc}")
    return stories


def discover_reddit_external_leads() -> list[CandidateStory]:
    stories: list[CandidateStory] = []
    for r_url in REDDIT_WATCH_FEEDS:
        check_budget("reddit_discovery")
        parts = urlparse(r_url).path.split("/")
        sub = parts[2] if len(parts) > 2 else "reddit"
        try:
            resp = _http_get(r_url, timeout=11, retries=1)
            children = resp.json().get("data", {}).get("children", [])
            count = 0
            for ch in children:
                post = ch.get("data") or {}
                if post.get("stickied") or post.get("over_18"):
                    continue
                title = _clean_html(post.get("title") or "")
                selftext = _clean_html(post.get("selftext") or "")
                ext_url = (post.get("url") or "").strip()
                created_ts = _parse_date_to_ts(post.get("created_utc"))
                ups = int(post.get("score") or 0)
                is_external = (
                    ext_url.startswith("http")
                    and "reddit.com" not in ext_url
                    and "redd.it" not in ext_url
                    and not ext_url.lower().endswith((".jpg", ".jpeg", ".png", ".gif", ".webp", ".mp4"))
                )
                if not is_external or len(title) < 18 or ups < 12:
                    continue
                if not _is_watch_story(title, f"{selftext[:200]} {ext_url}"):
                    continue
                stories.append(
                    CandidateStory(
                        title=title[:150],
                        url=ext_url,
                        source_name=f"r/{sub}->link",
                        snippet=selftext[:300],
                        full_text="",
                        published_ts=created_ts,
                    )
                )
                count += 1
                if count >= 4:
                    break
            log(f"Reddit r/{sub}: found {count} external article links.")
        except Exception as exc:
            log(f"Reddit {sub} skipped: {exc}")
    return stories


def discover_wikipedia_stories() -> list[CandidateStory]:
    queries = [
        "mechanical watch escapement history",
        "watchmaking controversy auction",
        "watch complication tourbillon moonphase",
        "military wristwatch history",
        "independent watchmaker movement",
    ]
    out: list[CandidateStory] = []
    q = random.choice(queries)
    try:
        resp = _http_get(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "query", "list": "search", "srsearch": q, "srlimit": 5, "format": "json"},
            timeout=11,
            retries=1,
        )
        for item in resp.json().get("query", {}).get("search", []):
            title = _clean_html(item.get("title") or "")
            snippet = _clean_html(item.get("snippet") or "")
            ts = _parse_date_to_ts(item.get("timestamp"))
            if title and _is_watch_story(title, snippet):
                url = f"https://en.wikipedia.org/wiki/{requests.utils.quote(title.replace(' ', '_'))}"
                out.append(
                    CandidateStory(
                        title=title[:150],
                        url=url,
                        source_name="Wikipedia",
                        snippet=snippet,
                        published_ts=ts,
                    )
                )
    except Exception as exc:
        log(f"Wikipedia discovery skipped: {exc}")
    return out


# ==============================================================================
# STEP 2: READ ACTUAL ARTICLES & STRICT CLAIM/ENTITY CORROBORATION
# ==============================================================================

def _extract_article_text(html_text: str) -> str:
    art_match = re.search(r"<article[^>]*>(.*?)</article>", html_text, flags=re.S | re.I)
    scope = art_match.group(1) if art_match else html_text
    paragraphs = re.findall(r"<p[^>]*>(.*?)</p>", scope, flags=re.S | re.I)
    good: list[str] = []
    for p in paragraphs:
        txt = _clean_html(p)
        if len(txt) >= 50 and not any(
            bad in txt.lower()
            for bad in ("cookie policy", "subscribe now", "newsletter", "all rights reserved", "sign in to")
        ):
            good.append(txt)
    return "\n\n".join(good)


def _fetch_wikipedia_page_text(query: str) -> tuple[str, str] | None:
    try:
        s_resp = _http_get(
            "https://en.wikipedia.org/w/api.php",
            params={"action": "query", "list": "search", "srsearch": query, "srlimit": 2, "format": "json"},
            timeout=11,
            retries=1,
        )
        hits = s_resp.json().get("query", {}).get("search", [])
        if not hits:
            return None
        page_title = hits[0]["title"]
        p_resp = _http_get(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "prop": "extracts",
                "explaintext": 1,
                "exchars": 3600,
                "titles": page_title,
                "format": "json",
            },
            timeout=11,
            retries=1,
        )
        pages = p_resp.json().get("query", {}).get("pages", {})
        for pg in pages.values():
            ext = _clean_html(pg.get("extract") or "")
            if len(ext) >= 220:
                return ext, page_title
    except Exception:
        pass
    return None


def _extract_specific_anchors(text: str) -> tuple[set[str], set[str]]:
    hard_anchors: set[str] = set()
    for m in re.findall(r"\b(?:1[789]\d{2}|20[0-2]\d)\b", text):
        hard_anchors.add(m)
    for m in re.findall(r"\b\d+(?:\.\d+)?\s*(?:mm|hz|vph|m|meters|metres|jewels|chf|usd)\b", text, flags=re.I):
        hard_anchors.add(re.sub(r"\s+", "", m.lower()))

    named_terms: set[str] = set()
    for cap in re.findall(r"\b[A-Z][a-zA-Z0-9-]{3,}\b", text):
        low = cap.lower()
        if low not in STOPWORDS:
            named_terms.add(low)
    return hard_anchors, named_terms


def read_and_corroborate_story(story: CandidateStory) -> bool:
    check_budget("read_and_verify")

    if len(story.full_text) < 250:
        if "en.wikipedia.org/wiki/" in story.url:
            slug = requests.utils.unquote(story.url.split("/wiki/")[-1].replace("_", " "))
            fetched = _fetch_wikipedia_page_text(slug)
            if fetched:
                story.full_text = fetched[0]
        else:
            try:
                resp = _http_get(story.url, timeout=13, retries=1)
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "json" in ctype:
                    story.full_text = _clean_html(json.dumps(resp.json()))[:3500]
                else:
                    story.full_text = _extract_article_text(resp.text)[:3800]
            except Exception as exc:
                log(f"Article fetch failed for '{story.title[:45]}': {exc}")

    if len(story.full_text) < 240 or not _is_watch_story(story.title, story.full_text):
        return False

    low_body = story.full_text.lower()
    if low_body.count("case diameter") + low_body.count("water resistance") + low_body.count("power reserve") >= 5:
        return False

    lead_sample = f"{story.title}. {story.full_text[:1000]}"
    s_hard, s_named = _extract_specific_anchors(lead_sample)
    key_terms = [
        w for w in re.findall(r"[A-Za-z0-9-]{3,}", story.title)
        if w.lower() not in STOPWORDS
    ][:4]

    story.corroborated = False
    story.corroboration_note = "single-source article"
    if len(key_terms) >= 2:
        wiki_res = _fetch_wikipedia_page_text(" ".join(key_terms[:3]))
        if wiki_res:
            wiki_text, wiki_title = wiki_res
            w_hard, w_named = _extract_specific_anchors(wiki_text[:2200])
            hard_match = sorted(s_hard & w_hard)
            named_match = sorted(s_named & w_named)
            if len(named_match) >= 2 and (len(hard_match) >= 1 or len(named_match) >= 3):
                story.corroborated = True
                story.corroboration_note = (
                    f"corroborated via '{wiki_title}' (hard={hard_match[:2]}, terms={named_match[:3]})"
                )

    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", story.full_text) if 45 <= len(s.strip()) <= 220]
    fact_sentences: list[str] = []
    for s in sentences:
        if re.search(
            r"(\b1[789]\d{2}\b|\b20[0-2]\d\b|\b\d+(?:,\d{3})*(?:\.\d+)?\s*(?:mm|hz|vph|m|meters|metres|dollars|usd|chf|swiss|jewels|seconds|minutes|hours)?\b)",
            s,
            flags=re.I,
        ):
            fact_sentences.append(s)
        if len(fact_sentences) >= 5:
            break
    if len(fact_sentences) < 2:
        fact_sentences = sentences[:4]

    story.verified_facts = fact_sentences
    return len(story.verified_facts) >= 2


# ==============================================================================
# STEP 3: FRESHNESS + STORY SCORING + NARRATIVE ARC CLASSIFICATION
# ==============================================================================

def _freshness_score(pub_ts: float | None, now_ts: float) -> float:
    if pub_ts is None or pub_ts <= 0:
        return 5.0
    age_hours = max(0.0, (now_ts - pub_ts) / 3600.0)
    if age_hours <= 24.0:
        return 25.0
    if age_hours <= 72.0:
        return 21.0
    if age_hours <= 168.0:
        return 14.0
    if age_hours <= 720.0:
        return 7.0
    return 2.0


def _detect_story_arc(story: CandidateStory) -> str:
    blob = f"{story.title} {story.full_text[:1200]}".lower()
    if any(k in blob for k in ("mistake", "failed", "recall", "flaw", "bug", "error", "broke", "wrong")):
        return "mistake"
    if any(k in blob for k in ("dispute", "controversy", "lawsuit", "fake", "forged", "auction", "debate", "claim")):
        return "controversy"
    if any(k in blob for k in ("gamble", "bet", "risk", "pivot", "acquired", "overhaul", "launched")):
        return "gamble"
    if any(k in blob for k in ("strange", "bizarre", "unusual", "quirk", "weird", "mystery", "hidden")):
        return "bizarre"
    return "invention"


def score_candidate_story(story: CandidateStory, history: dict[str, Any], now_ts: float) -> float:
    blob = f"{story.title} {story.full_text[:1500]}".lower()

    fresh = _freshness_score(story.published_ts, now_ts)
    if story.source_name == "Wikipedia":
        fresh = min(fresh, 5.0)

    tension_terms = ["controversy", "mystery", "dispute", "failed", "secret", "breakthrough", "challenge", "unusual", "risk", "clash"]
    narrative = min(25.0, 8.0 + 3.4 * sum(1 for t in tension_terms if t in blob))

    fact_count = len(story.verified_facts)
    corrob_bonus = 4.0 if story.corroborated else 0.0
    facts_pts = min(20.0, fact_count * 3.5 + corrob_bonus)

    stakes_terms = ["watchmaker", "collector", "brand", "industry", "market", "price", "value", "accuracy", "history", "founder"]
    stakes = min(15.0, 4.0 + 2.2 * sum(1 for s in stakes_terms if s in blob))

    visual_terms = ["movement", "dial", "escapement", "chronograph", "tourbillon", "case", "bezel", "strap", "workshop", "moon"]
    visual_pts = min(10.0, 4.0 + 1.5 * sum(1 for v in visual_terms if v in blob))

    recent_subj = set(history.get("recent_subjects") or [])
    story_subj = set(_extract_subject_tokens(f"{story.title} {story.full_text[:400]}"))
    overlap_count = len(story_subj & recent_subj)
    novelty = max(0.0, 5.0 - overlap_count * 1.5)

    penalty = 0.0
    if len(story.full_text) < 420:
        penalty += 6.0
    if overlap_count >= 3:
        penalty += 8.0
    if any(pr in blob for pr in ("press release", "announces new color", "now available in three colors")):
        penalty += 5.0

    total = fresh + narrative + facts_pts + stakes + visual_pts + novelty - penalty
    return round(max(0.0, total), 2)


def _pick_rotating_fallback(history: dict[str, Any]) -> CandidateStory:
    pool = ROTATING_HISTORICAL_POOL
    seen_fps = set(history.get("seen_story_fps") or [])
    start_idx = int(history.get("fallback_index") or 0) % len(pool)

    chosen_item: dict[str, Any] | None = None
    for offset in range(len(pool)):
        cand = pool[(start_idx + offset) % len(pool)]
        fp = _story_fp(cand["title"], cand["url"])
        if fp not in seen_fps:
            chosen_item = cand
            history["fallback_index"] = (start_idx + offset + 1) % len(pool)
            break

    if chosen_item is None:
        chosen_item = pool[start_idx]
        history["fallback_index"] = (start_idx + 1) % len(pool)

    return CandidateStory(
        title=chosen_item["title"],
        url=chosen_item["url"],
        source_name=chosen_item["source_name"],
        snippet=chosen_item["body"][:260],
        full_text=chosen_item["body"],
        published_ts=chosen_item["published_ts"],
        corroborated=True,
        corroboration_note="curated historical entry",
        verified_facts=list(chosen_item["facts"]),
        arc=chosen_item["arc"],
        score=10.0,
        is_fallback=True,
    )


def select_best_story(history: dict[str, Any]) -> CandidateStory:
    seen_fps = set(history.get("seen_story_fps") or [])
    now_ts = time.time()

    raw_candidates: list[CandidateStory] = []
    for attempt in range(2):
        check_budget("discover_candidates")
        raw_candidates.extend(discover_rss_stories())
        raw_candidates.extend(discover_reddit_external_leads())
        if len(raw_candidates) < 3:
            raw_candidates.extend(discover_wikipedia_stories())
        if raw_candidates:
            break
        if attempt == 0:
            time.sleep(1.5)

    deduped: list[CandidateStory] = []
    seen_in_run: set[str] = set()
    for c in raw_candidates:
        fp = _story_fp(c.title, c.url)
        if fp in seen_fps or fp in seen_in_run:
            continue
        seen_in_run.add(fp)
        deduped.append(c)

    dated = sorted([c for c in deduped if c.published_ts], key=lambda s: s.published_ts or 0.0, reverse=True)
    undated = [c for c in deduped if not c.published_ts]
    random.shuffle(undated)
    ordered = dated + undated

    verified: list[CandidateStory] = []
    for cand in ordered[:12]:
        check_budget("verify_story_pool")
        if read_and_corroborate_story(cand):
            cand.arc = _detect_story_arc(cand)
            cand.score = score_candidate_story(cand, history, now_ts)
            verified.append(cand)
            log(
                f"Candidate verified | score={cand.score} | arc={cand.arc} | "
                f"corroborated={cand.corroborated} ({cand.corroboration_note}) | {cand.title}"
            )
        if len(verified) >= 5:
            break

    if verified:
        verified.sort(key=lambda s: s.score, reverse=True)
        chosen = verified[0]
        log(f"Chosen story: '{chosen.title}' (score={chosen.score}, url={chosen.url})")
        return chosen

    log("Live discovery returned no verified candidate; rotating through historical pool.")
    return _pick_rotating_fallback(history)


# ==============================================================================
# STEP 4: AI SCRIPTWRITER + FACT-GROUNDED FALLBACK
# ==============================================================================

def _clean_line(s: str) -> str:
    txt = re.sub(r"\s+", " ", (s or "")).strip()
    low = txt.lower()
    for bad in BANNED_PHRASES:
        if bad in low:
            txt = re.sub(re.escape(bad), "", txt, flags=re.IGNORECASE).strip(" ,.-:")
    return txt


def _call_json_llm(prompt: str, temperature: float = 0.82) -> dict[str, Any] | None:
    if GEMINI_KEY:
        for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": GEMINI_KEY},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {
                            "temperature": temperature,
                            "responseMimeType": "application/json",
                        },
                    },
                    timeout=30,
                )
                if r.status_code == 200:
                    raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    s, e = raw.find("{"), raw.rfind("}")
                    if s != -1 and e > s:
                        return json.loads(raw[s : e + 1])
            except Exception as exc:
                log(f"Gemini [{model}] skipped: {exc}")

    if GH_MODELS_TOKEN:
        for model in ("openai/gpt-4o-mini", "openai/gpt-4.1-mini"):
            try:
                r = requests.post(
                    "https://models.github.ai/inference/chat/completions",
                    headers={
                        "Authorization": f"Bearer {GH_MODELS_TOKEN}",
                        "Accept": "application/vnd.github+json",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": model,
                        "temperature": temperature,
                        "messages": [{"role": "user", "content": prompt}],
                    },
                    timeout=30,
                )
                if r.status_code == 200:
                    raw = r.json()["choices"][0]["message"]["content"]
                    s, e = raw.find("{"), raw.rfind("}")
                    if s != -1 and e > s:
                        return json.loads(raw[s : e + 1])
            except Exception as exc:
                log(f"GitHub Models [{model}] skipped: {exc}")

    return None


def _llm_badass_script(story: CandidateStory, fallback_beats: list[tuple[str, str]]) -> list[tuple[str, str]] | None:
    facts_str = "\n".join(f"- {f}" for f in story.verified_facts[:4])
    beats_str = "\n".join(f"- {role}: {txt}" for role, txt in fallback_beats)
    prompt = (
        "You are the lead writer for THE CHRONO ARCHIVE, a sharp, punchy horology Instagram Reel.\n"
        "Write a 4-scene narration (85-108 spoken words total, ~40-50 seconds at natural human pace) "
        "that hooks viewers immediately, builds real tension or intrigue, and lands a crisp closing line.\n"
        "Use natural spoken cadence with short clauses and periods/commas so a human voiceover reads it "
        "smoothly. Never use cheesy hype, listicle filler, or canned AI phrases. Stick strictly to real facts.\n\n"
        f"Story Title: {story.title}\n"
        f"Source: {story.source_name}\n"
        f"Verified Facts:\n{facts_str}\n"
        f"Reference Notes:\n{beats_str}\n\n"
        'Return ONLY valid JSON: {"scenes": [{"role": "hook", "narration": "..."}, ...]}'
    )
    data = _call_json_llm(prompt, temperature=0.82)
    if not isinstance(data, dict):
        return None
    sc_list = data.get("scenes")
    if not isinstance(sc_list, list) or len(sc_list) < 3:
        return None
    out: list[tuple[str, str]] = []
    for item in sc_list[:4]:
        if isinstance(item, dict):
            role = str(item.get("role") or "scene").strip()
            line = _clean_line(str(item.get("narration") or ""))
            if line:
                out.append((role, line))
    wc = sum(len(n.split()) for _, n in out)
    if 75 <= wc <= 122 and len(out) >= 3:
        log(f"AI Scriptwriter produced {len(out)} scenes ({wc} words).")
        return out
    return None


def _fit_word_budget(lines: list[tuple[str, str]], target_max: int = 110) -> list[tuple[str, str]]:
    total = sum(len(n.split()) for _, n in lines)
    if total <= target_max:
        return lines
    trimmed: list[tuple[str, str]] = []
    running = 0
    for role, txt in lines:
        words = txt.split()
        if running + len(words) <= target_max:
            trimmed.append((role, txt))
            running += len(words)
        else:
            keep = max(0, target_max - running)
            if keep >= 6:
                short_txt = " ".join(words[:keep]).rstrip(",;:- ")
                if not short_txt.endswith((".", "!", "?")):
                    short_txt += "."
                trimmed.append((role, short_txt))
                running += keep
            break
    return trimmed if trimmed else lines


def build_story_script(story: CandidateStory) -> list[StoryScene]:
    facts = story.verified_facts or [story.snippet or story.title]
    f0 = re.sub(r"\s+", " ", facts[0]).strip()
    f1 = re.sub(r"\s+", " ", facts[1] if len(facts) > 1 else story.snippet or f0).strip()
    f2 = re.sub(r"\s+", " ", facts[2] if len(facts) > 2 else f0).strip()

    def _cap_clause(s: str, limit: int = 130) -> str:
        if len(s) <= limit:
            return s
        return s[:limit].rsplit(" ", 1)[0].rstrip(",;:- ") + "."

    c0, c1, c2 = _cap_clause(f0), _cap_clause(f1), _cap_clause(f2, 120)
    short_title = story.title[:68].rsplit(" ", 1)[0].strip() if len(story.title) > 68 else story.title

    openers = [
        f"{short_title} hits harder once you look past the headline.",
        f"With {short_title}, the real story starts where the press release stops.",
        f"{short_title} has a sharper angle under the hood than most releases.",
        f"Look closer at {short_title}, and the mechanics tell a better story.",
    ]
    closers = [
        "In watches, real-world execution always separates hype from staying power.",
        "Specs start the argument, but wrist time decides who wins.",
        "That balance of design and function is what keeps watch nerds hooked.",
        "On the wrist, small choices usually outlast big claims.",
    ]
    seed_val = int(hashlib.md5(f"{story.title}|{story.url}".encode("utf-8")).hexdigest()[:8], 16)
    opener = openers[seed_val % len(openers)]
    closer = closers[(seed_val // len(openers)) % len(closers)]

    fallback_beats: list[tuple[str, str]] = [
        ("hook", opener),
        ("evidence", c0),
        ("detail", c1 if c1 != c0 else c2),
        ("payoff", f"{c2 if c2 not in (c0, c1) else ''} {closer}".strip()),
    ]

    chosen_lines = _llm_badass_script(story, fallback_beats) or fallback_beats
    fitted = _fit_word_budget(chosen_lines, target_max=110)

    scenes: list[StoryScene] = []
    for idx, (role, narration) in enumerate(fitted[:4]):
        clean = _clean_line(narration)
        if not clean:
            continue
        scenes.append(
            StoryScene(
                scene_num=idx + 1,
                role=role,
                narration=clean,
                subtle_push_in=(idx == 0 or idx == len(fitted[:4]) - 1),
            )
        )

    final_wc = sum(len(s.narration.split()) for s in scenes)
    log(f"Script ready: scenes={len(scenes)}, words={final_wc}")
    return scenes


def build_caption(story: CandidateStory, scenes: list[StoryScene]) -> str:
    opener = scenes[0].narration if scenes else story.title
    tags = "#horology #watches #watchmaking #watchcollector #watchhistory #thechronoarchive"
    return f"{story.title}\n\n{opener}\n\n{tags}"


# ==============================================================================
# VOICEOVER & TIMING (HUMAN-PACED EDGE TTS + NATURAL PUNCTUATION TIMING)
# ==============================================================================

def _prep_spoken_text(text: str) -> str:
    # Subtle breathing pauses after semicolons/colons/em-dashes for natural cadence
    s = re.sub(r"\s*[—–]\s*", ", ", text)
    s = re.sub(r"\s*;\s*", ". ", s)
    return re.sub(r"\s+", " ", s).strip()


async def _edge_tts_synth(text: str, out_mp3: Path, voice: str) -> None:
    comm = edge_tts.Communicate(text=text, voice=voice, rate="+0%", pitch="+0Hz")
    await comm.save(str(out_mp3))


def _estimate_scene_word_timings(narration: str, duration: float) -> list[tuple[str, float, float]]:
    tokens = [t for t in narration.split() if t.strip()]
    if not tokens:
        return [("Horology", 0.0, duration)]

    weights: list[float] = []
    for tok in tokens:
        letters = re.sub(r"[^A-Za-z]", "", tok)
        syl = max(1, len(re.findall(r"[aeiouyAEIOUY]+", letters)))
        w = float(syl) + 0.25
        if tok.endswith((",", ";", "—", "–")):
            w += 0.8
        elif tok.endswith((".", "!", "?")):
            w += 1.15
        elif "..." in tok:
            w += 1.25
        weights.append(w)

    total_w = sum(weights) or float(len(tokens))
    usable_dur = max(0.5, duration - 0.15)
    cursor = 0.0
    out: list[tuple[str, float, float]] = []
    for tok, wt in zip(tokens, weights):
        span = (wt / total_w) * usable_dur
        start = cursor
        end = min(duration, cursor + span)
        out.append((tok, start, max(start + 0.06, end)))
        cursor = end
    return out


def synthesize_voices(scenes: list[StoryScene], audio_dir: Path) -> None:
    audio_dir.mkdir(parents=True, exist_ok=True)
    voice_chain = [VOICE_NAME, "en-US-GuyNeural", "en-GB-RyanNeural"]
    for sc in scenes:
        check_budget("synthesize_voices")
        mp3_path = audio_dir / f"scene_{sc.scene_num:02d}.mp3"
        spoken = _prep_spoken_text(sc.narration)
        last_exc: Exception | None = None
        for v_name in voice_chain:
            try:
                asyncio.run(_edge_tts_synth(spoken, mp3_path, v_name))
                last_exc = None
                break
            except Exception as exc:
                last_exc = exc
                log(f"Edge TTS voice '{v_name}' hiccup on scene {sc.scene_num}: {exc}")
                time.sleep(0.8)
        if last_exc is not None:
            raise last_exc

        sc.audio_path = mp3_path
        sc.duration = get_media_duration(mp3_path)
        sc.words = _estimate_scene_word_timings(sc.narration, sc.duration)


# ==============================================================================
# STEP 5: AI SCENE EDITOR + STRICT HOROLOGY IMAGE/VIDEO RELEVANCE
# ==============================================================================

def _llm_scene_editor(scenes: list[StoryScene]) -> dict[int, list[str]] | None:
    scene_payload = [
        {"scene_num": s.scene_num, "role": s.role, "narration": s.narration}
        for s in scenes
    ]
    prompt = (
        "You are a video editor picking stock footage/photo queries for a horology Reel.\n"
        "For EACH scene below, provide 3 short search queries (2-4 words each) that depict "
        "concrete horology visuals matching what that scene says—such as mechanical watch gears, "
        "escapement balance wheel, watchmaker workbench with loupe, wristwatch dial, bezel, "
        "chronograph pushers, or luxury steel watch close-up.\n"
        "NEVER use phonographs, gramophones, horns, cars, portraits, or vague abstract words.\n\n"
        f"Scenes:\n{json.dumps(scene_payload)}\n\n"
        'Return ONLY valid JSON: {"edits": [{"scene_num": 1, "queries": ["...", "...", "..."]}]}'
    )
    data = _call_json_llm(prompt, temperature=0.45)
    if not isinstance(data, dict):
        return None
    edits = data.get("edits")
    if not isinstance(edits, list):
        return None

    result: dict[int, list[str]] = {}
    for ed in edits:
        if not isinstance(ed, dict):
            continue
        try:
            snum = int(ed.get("scene_num"))
        except (TypeError, ValueError):
            continue
        raw_qs = ed.get("queries")
        if not isinstance(raw_qs, list):
            continue
        cleaned_qs: list[str] = []
        for q in raw_qs:
            qs = re.sub(r"\s+", " ", str(q or "")).strip()
            low_q = qs.lower()
            if not qs or any(bad in low_q for bad in BLOCKED_VISUAL_TERMS):
                continue
            if not any(h in low_q for h in HOROLOGY_MEDIA_TERMS):
                qs = f"watch {qs}"
            cleaned_qs.append(qs[:55])
        if cleaned_qs:
            result[snum] = cleaned_qs[:4]
    return result or None


def queries_for_scene(scene: StoryScene) -> list[str]:
    low = scene.narration.lower()
    queries: list[str] = []

    concept_rules: list[tuple[list[str], str]] = [
        (["escapement", "pallet", "balance wheel", "hairspring", "oscillat", "co-axial"], "watch balance wheel escapement"),
        (["gear", "gears", "mainspring", "torque", "spring", "barrel", "calibre", "caliber", "rotor"], "watch movement gears close up"),
        (["watchmaker", "bench", "workshop", "assembled", "finishing", "loupe", "tweezers"], "watchmaker working watch movement"),
        (["chronograph", "pusher", "stopwatch", "tachymeter"], "chronograph wristwatch dial close up"),
        (["gmt", "time zone", "travel", "dual time", "24-hour"], "gmt wristwatch dial close up"),
        (["dive", "diver", "water", "depth", "ocean", "pressure", "bezel"], "dive wristwatch bezel close up"),
        (["quartz", "battery", "crystal", "electronic"], "quartz wristwatch movement"),
        (["auction", "collector", "vintage", "dial", "patina", "antique"], "vintage wristwatch dial close up"),
    ]

    for triggers, q in concept_rules:
        if any(tr in low for tr in triggers) and q not in queries:
            queries.append(q)
        if len(queries) >= 3:
            break

    nouns = [
        re.sub(r"[^a-z0-9-]", "", w.lower())
        for w in scene.narration.split()
    ]
    nouns = [
        n for n in nouns
        if len(n) >= 4 and n not in STOPWORDS and n not in BLOCKED_VISUAL_TERMS
    ]
    if nouns:
        anchored = f"watch {' '.join(nouns[:2])}".strip()
        if anchored not in queries:
            queries.append(anchored)

    scene_fallbacks = [
        ["mechanical wristwatch dial close up", "wristwatch movement gears"],
        ["watchmaker bench tools", "analog wristwatch bezel"],
        ["mechanical watch movement macro", "classic wristwatch dial"],
        ["wristwatch close up dark", "watch movement gears"],
    ]
    for fb in scene_fallbacks[(scene.scene_num - 1) % len(scene_fallbacks)]:
        if len(queries) >= 4:
            break
        if fb not in queries:
            queries.append(fb)

    return queries[:4]


def assign_scene_visual_queries(scenes: list[StoryScene]) -> None:
    ai_edits = _llm_scene_editor(scenes) or {}
    for sc in scenes:
        sc.visual_queries = ai_edits.get(sc.scene_num) or queries_for_scene(sc)
        log(f"Scene {sc.scene_num} ({sc.role}) queries: {sc.visual_queries}")


def _media_matches_watch_context(meta_blob: str, query: str) -> bool:
    low_meta = meta_blob.lower()
    if any(bad in low_meta for bad in BLOCKED_VISUAL_TERMS):
        return False
    if any(h in low_meta for h in HOROLOGY_MEDIA_TERMS):
        return True
    q_words = [w for w in re.findall(r"[a-z0-9]{4,}", query.lower()) if w not in STOPWORDS]
    return any(w in low_meta for w in q_words)


def _search_pexels(query: str, blocked_ids: set[str], out_dir: Path, scene_num: int) -> MediaAsset | None:
    if not PEXELS_API_KEY:
        return None
    try:
        resp = _http_get(
            "https://api.pexels.com/videos/search",
            params={"query": query, "per_page": 8, "size": "medium"},
            headers={"Authorization": PEXELS_API_KEY},
            timeout=12,
            retries=1,
        )
        for vid in resp.json().get("videos", []):
            vid_id = f"pexels:{vid.get('id')}"
            if vid_id in blocked_ids:
                continue
            page_url = (vid.get("url") or "https://www.pexels.com").strip()
            slug_blob = page_url.replace("-", " ").replace("/", " ")
            if not _media_matches_watch_context(slug_blob, query):
                continue
            dur = float(vid.get("duration") or 0)
            if dur < 3.0 or dur > 45.0:
                continue
            files = [
                vf for vf in vid.get("video_files", [])
                if vf.get("link") and 640 <= int(vf.get("width") or 0) <= 1920
            ]
            files.sort(key=lambda x: abs(int(x.get("width") or 1280) - 1080))
            for vf in files[:2]:
                dl = _http_get(vf["link"], timeout=22, retries=1)
                if len(dl.content) > 15 * 1024 * 1024:
                    continue
                path = out_dir / f"s{scene_num}_px_{vid.get('id')}.mp4"
                path.write_bytes(dl.content)
                info = ffprobe_json(path)
                v_st = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
                if not v_st:
                    path.unlink(missing_ok=True)
                    continue
                vw = int(v_st[0].get("width") or 1080)
                vh = int(v_st[0].get("height") or 1920)
                user_name = ((vid.get("user") or {}).get("name") or "Pexels contributor").strip()
                return MediaAsset(
                    kind="video",
                    path=path,
                    asset_id=vid_id,
                    provider="Pexels",
                    creator=user_name,
                    license_name="Pexels License",
                    source_page_url=page_url,
                    width=vw,
                    height=vh,
                    duration=get_media_duration(path),
                )
    except Exception as exc:
        log(f"Pexels search failed for '{query}': {exc}")
    return None


def _search_pixabay(query: str, blocked_ids: set[str], out_dir: Path, scene_num: int) -> MediaAsset | None:
    if not PIXABAY_API_KEY:
        return None
    try:
        resp = _http_get(
            "https://pixabay.com/api/videos/",
            params={"key": PIXABAY_API_KEY, "q": query, "per_page": 8, "safesearch": "true"},
            timeout=12,
            retries=1,
        )
        for hit in resp.json().get("hits", []):
            pid = f"pixabay:{hit.get('id')}"
            if pid in blocked_ids:
                continue
            tags_blob = f"{hit.get('tags') or ''} {hit.get('pageURL') or ''}"
            if not _media_matches_watch_context(tags_blob, query):
                continue
            vids = hit.get("videos", {})
            chosen = vids.get("medium") or vids.get("large") or {}
            url = chosen.get("url")
            if not url:
                continue
            dl = _http_get(url, timeout=22, retries=1)
            if len(dl.content) > 15 * 1024 * 1024:
                continue
            path = out_dir / f"s{scene_num}_pb_{hit.get('id')}.mp4"
            path.write_bytes(dl.content)
            info = ffprobe_json(path)
            v_st = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
            if not v_st:
                path.unlink(missing_ok=True)
                continue
            vw = int(v_st[0].get("width") or 1280)
            vh = int(v_st[0].get("height") or 720)
            user_name = (hit.get("user") or "Pixabay contributor").strip()
            page_url = (hit.get("pageURL") or "https://pixabay.com").strip()
            return MediaAsset(
                kind="video",
                path=path,
                asset_id=pid,
                provider="Pixabay",
                creator=user_name,
                license_name="Pixabay Content License",
                source_page_url=page_url,
                width=vw,
                height=vh,
                duration=get_media_duration(path),
            )
    except Exception as exc:
        log(f"Pixabay search failed for '{query}': {exc}")
    return None


def _search_wikimedia_still(query: str, blocked_ids: set[str], out_dir: Path, scene_num: int) -> MediaAsset | None:
    try:
        resp = _http_get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": f"filetype:bitmap {query}",
                "gsrnamespace": 6,
                "gsrlimit": 6,
                "prop": "imageinfo",
                "iiprop": "url|size|mime|extmetadata",
                "format": "json",
            },
            timeout=12,
            retries=1,
        )
        pages = resp.json().get("query", {}).get("pages", {})
        for page_id, pdata in pages.items():
            wid = f"wikimedia:{page_id}"
            if wid in blocked_ids:
                continue
            infos = pdata.get("imageinfo") or []
            if not infos:
                continue
            info = infos[0]
            mime = (info.get("mime") or "").lower()
            url = info.get("url") or ""
            iw = int(info.get("width") or 0)
            ih = int(info.get("height") or 0)
            if mime not in ("image/jpeg", "image/png", "image/webp") or not url or iw < 600 or ih < 400:
                continue

            extmeta = info.get("extmetadata") or {}
            title_lower = _clean_html(pdata.get("title") or "").lower()
            desc_lower = _clean_html(((extmeta.get("ImageDescription") or {}).get("value")) or "").lower()
            meta_blob = f"{title_lower} {desc_lower}"
            if not _media_matches_watch_context(meta_blob, query):
                continue

            artist_raw = _clean_html(((extmeta.get("Artist") or {}).get("value")) or "Wikimedia contributor")
            lic_short = _clean_html(((extmeta.get("LicenseShortName") or {}).get("value")) or "CC / Public Domain (verify)")
            desc_url = f"https://commons.wikimedia.org/?curid={page_id}"

            dl = _http_get(url, timeout=18, retries=1)
            if len(dl.content) > 10 * 1024 * 1024:
                continue
            ext = ".png" if "png" in mime else ".jpg"
            path = out_dir / f"s{scene_num}_wk_{page_id}{ext}"
            path.write_bytes(dl.content)
            with Image.open(path) as im:
                im.verify()
            with Image.open(path) as im:
                aw, ah = im.size
            return MediaAsset(
                kind="image",
                path=path,
                asset_id=wid,
                provider="Wikimedia Commons",
                creator=artist_raw[:80],
                license_name=lic_short[:80],
                source_page_url=desc_url,
                width=aw,
                height=ah,
                duration=0.0,
            )
    except Exception as exc:
        log(f"Wikimedia still failed for '{query}': {exc}")
    return None


def _wrap_lines(text: str, font: ImageFont.ImageFont, max_w: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        test = f"{cur} {w}"
        box = ImageDraw.Draw(Image.new("RGB", (10, 10))).textbbox((0, 0), test, font=font)
        if (box[2] - box[0]) <= max_w:
            cur = test
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _render_editorial_card(headline: str, out_png: Path) -> None:
    img = Image.new("RGB", (W, H), (14, 15, 18))
    draw = ImageDraw.Draw(img)
    draw.line((W // 2 - 75, 865, W // 2 + 75, 865), fill=(198, 162, 92), width=3)
    font = get_font(54, bold=True)
    y = 910
    for line in _wrap_lines(headline, font, W - 220)[:3]:
        box = draw.textbbox((0, 0), line, font=font)
        draw.text(((W - (box[2] - box[0])) // 2, y), line, font=font, fill=(244, 239, 228))
        y += 72
    img.save(out_png, quality=95)


def select_scene_media(
    scenes: list[StoryScene],
    story: CandidateStory,
    history: dict[str, Any],
    media_dir: Path,
) -> list[MediaAsset]:
    media_dir.mkdir(parents=True, exist_ok=True)
    historical_ids = set(history.get("recent_media_ids") or [])
    run_used_ids: set[str] = set()
    assets: list[MediaAsset] = []

    for sc in scenes:
        check_budget("select_media")
        asset: MediaAsset | None = None

        strict_blocked = historical_ids | run_used_ids
        for q in sc.visual_queries:
            asset = _search_pexels(q, strict_blocked, media_dir, sc.scene_num)
            if asset:
                break
            asset = _search_pixabay(q, strict_blocked, media_dir, sc.scene_num)
            if asset:
                break

        if not asset:
            for q in sc.visual_queries:
                asset = _search_pexels(q, run_used_ids, media_dir, sc.scene_num)
                if asset:
                    break
                asset = _search_pixabay(q, run_used_ids, media_dir, sc.scene_num)
                if asset:
                    break

        if not asset:
            for q in sc.visual_queries:
                asset = _search_wikimedia_still(q, run_used_ids, media_dir, sc.scene_num)
                if asset:
                    break

        if not asset:
            card_png = media_dir / f"editorial_{sc.scene_num}.png"
            _render_editorial_card(story.title, card_png)
            asset = MediaAsset(
                kind="image",
                path=card_png,
                asset_id=f"card_{sc.scene_num}",
                provider="Local Editorial Card",
                creator="The Chrono Archive",
                license_name="Original Editorial Graphic",
                source_page_url="local://editorial-card",
                width=W,
                height=H,
                duration=0.0,
            )

        run_used_ids.add(asset.asset_id)
        assets.append(asset)
        log(
            f"Scene {sc.scene_num} asset -> {asset.asset_id} ({asset.provider}) | "
            f"creator='{asset.creator}' | license='{asset.license_name}' | url={asset.source_page_url}"
        )

    return assets


def log_attribution_manifest(story: CandidateStory, assets: list[MediaAsset]) -> None:
    log("=== ATTRIBUTION & SOURCE RECORD ===")
    log(f"Story Source: {story.source_name} | {story.url} | corroborated={story.corroborated}")
    for idx, a in enumerate(assets, start=1):
        log(f"  Scene {idx}: id={a.asset_id} | creator={a.creator} | license={a.license_name} | ref={a.source_page_url}")


# ==============================================================================
# CAPTIONS (NATURAL PHRASE GROUPINGS, SAFE MARGINS, SELECTIVE WORD HIGHLIGHT)
# ==============================================================================

def _fmt_ass_ts(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _choose_highlight_index(phrase: list[tuple[str, float, float]]) -> int:
    best_i = -1
    best_len = 0
    for i, (tok, _, _) in enumerate(phrase):
        clean = re.sub(r"[^A-Za-z0-9-]", "", tok)
        if len(clean) >= 6 and clean.lower() not in STOPWORDS and len(clean) > best_len:
            best_len = len(clean)
            best_i = i
    return best_i


def write_captions_ass(scenes: list[StoryScene], out_ass: Path) -> None:
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 1
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: DocCaption,DejaVu Sans,50,&H00E4EFF4,&H005CA2C6,&H00100E0B,&H7009090B,-1,0,0,0,100,100,0.4,0,1,3,1.5,2,115,115,345,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header.strip()]
    cursor = 0.0

    for sc in scenes:
        words = sc.words or _estimate_scene_word_timings(sc.narration, sc.duration)
        phrases: list[list[tuple[str, float, float]]] = []
        buf: list[tuple[str, float, float]] = []

        for tok, ws, we in words:
            buf.append((tok, ws, we))
            ends_clause = tok.endswith((",", ";", ".", "!", "?", "—", "–")) or tok.endswith("...")
            char_count = sum(len(x[0]) for x in buf) + max(0, len(buf) - 1)
            if (ends_clause and len(buf) >= 2) or len(buf) >= 7 or char_count >= 38:
                phrases.append(buf)
                buf = []
        if buf:
            phrases.append(buf)

        for phrase in phrases:
            start_abs = cursor + phrase[0][1]
            end_abs = max(start_abs + 0.35, cursor + phrase[-1][2])
            hi_idx = _choose_highlight_index(phrase)

            parts: list[str] = []
            for idx_w, (tok, _, _) in enumerate(phrase):
                safe = tok.replace("{", "").replace("}", "")
                if idx_w == hi_idx:
                    parts.append(r"{\c&H005CA2C6&}" + safe + r"{\c&H00E4EFF4&}")
                else:
                    parts.append(safe)

            lines.append(
                f"Dialogue: 0,{_fmt_ass_ts(start_abs)},{_fmt_ass_ts(end_abs)},DocCaption,,0,0,0,,{' '.join(parts)}"
            )

        cursor += sc.duration

    out_ass.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ==============================================================================
# VIDEO EDITING & AUDIO MIXING (STABLE SHOTS, REAL PUSH-IN WHEN ENABLED)
# ==============================================================================

def _scene_video_filter(scene: StoryScene, asset: MediaAsset) -> str:
    grade = "eq=contrast=1.05:brightness=-0.02:saturation=0.90,vignette=PI/6"
    if asset.kind == "video":
        return (
            f"scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},fps={FPS},{grade},format=yuv420p"
        )

    frames = max(30, int(round(scene.duration * FPS)))
    denom = max(1, frames - 1)
    zoom_expr = f"1.0+0.04*(on/{denom})" if scene.subtle_push_in else "1.0"
    return (
        f"scale=1620:2880:force_original_aspect_ratio=increase,"
        f"crop=1620:2880,"
        f"zoompan=z='{zoom_expr}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d={frames}:s={W}x{H}:fps={FPS},{grade},format=yuv420p"
    )


def _render_scene_video(scene: StoryScene, asset: MediaAsset, out_mp4: Path) -> None:
    dur = max(1.0, scene.duration)
    vf = _scene_video_filter(scene, asset)

    if asset.kind == "video":
        max_start = max(0.0, asset.duration - dur - 0.1)
        start_sec = random.uniform(0.0, max_start) if max_start > 0.25 else 0.0
        run_ffmpeg(
            [
                "-ss", f"{start_sec:.3f}",
                "-stream_loop", "-1",
                "-i", str(asset.path),
                "-t", f"{dur:.3f}",
                "-vf", vf,
                "-r", str(FPS),
                "-c:v", "libx264",
                "-profile:v", "high",
                "-level", "4.1",
                "-preset", "veryfast",
                "-crf", "21",
                "-an",
                str(out_mp4),
            ],
            timeout=120,
        )
    else:
        run_ffmpeg(
            [
                "-loop", "1",
                "-i", str(asset.path),
                "-t", f"{dur:.3f}",
                "-vf", vf,
                "-r", str(FPS),
                "-c:v", "libx264",
                "-profile:v", "high",
                "-level", "4.1",
                "-preset", "veryfast",
                "-crf", "21",
                "-an",
                str(out_mp4),
            ],
            timeout=120,
        )


def _find_local_music() -> Path | None:
    if not MUSIC_DIR.exists() or not MUSIC_DIR.is_dir():
        return None
    exts = {".mp3", ".wav", ".m4a", ".ogg", ".flac"}
    files = [p for p in MUSIC_DIR.iterdir() if p.is_file() and p.suffix.lower() in exts]
    return random.choice(files) if files else None


def render_final_reel(
    scenes: list[StoryScene],
    assets: list[MediaAsset],
    ass_path: Path,
    work_dir: Path,
    final_mp4: Path,
) -> Path:
    scene_clips: list[Path] = []
    for sc, asset in zip(scenes, assets):
        check_budget("render_scene_clips")
        clip_p = work_dir / f"scene_{sc.scene_num:02d}.mp4"
        _render_scene_video(sc, asset, clip_p)
        scene_clips.append(clip_p)

    vid_concat = work_dir / "concat_video.txt"
    vid_concat.write_text("\n".join(f"file '{p.resolve()}'" for p in scene_clips) + "\n", encoding="utf-8")
    joined_vid = work_dir / "joined_video.mp4"
    run_ffmpeg(["-f", "concat", "-safe", "0", "-i", str(vid_concat), "-c", "copy", str(joined_vid)], timeout=90)

    aud_concat = work_dir / "concat_audio.txt"
    aud_concat.write_text(
        "\n".join(f"file '{sc.audio_path.resolve()}'" for sc in scenes if sc.audio_path) + "\n",
        encoding="utf-8",
    )
    joined_voice = work_dir / "joined_voice.wav"
    run_ffmpeg(
        ["-f", "concat", "-safe", "0", "-i", str(aud_concat), "-c:a", "pcm_s16le", "-ar", "44100", "-ac", "1", str(joined_voice)],
        timeout=90,
    )

    total_dur = min(MAX_REEL_DURATION_SEC, get_media_duration(joined_voice))
    escaped_ass = str(ass_path.resolve()).replace("\\", "/").replace(":", "\\:")
    music_file = _find_local_music()
    final_mp4.parent.mkdir(parents=True, exist_ok=True)

    check_budget("final_encode")
    if music_file:
        log(f"Mixing local music '{music_file.name}' ducked to 0.10 under voiceover.")
        run_ffmpeg(
            [
                "-i", str(joined_vid),
                "-i", str(joined_voice),
                "-stream_loop", "-1",
                "-i", str(music_file),
                "-t", f"{total_dur:.3f}",
                "-filter_complex",
                f"[0:v]ass='{escaped_ass}',format=yuv420p[vout];"
                f"[1:a]volume=1.05,aresample=44100,apad[v];"
                f"[2:a]volume=0.10,aresample=44100[m];"
                f"[v][m]amix=inputs=2:duration=first:dropout_transition=0.4[aout]",
                "-map", "[vout]",
                "-map", "[aout]",
                "-c:v", "libx264",
                "-profile:v", "high",
                "-level", "4.1",
                "-preset", "fast",
                "-crf", "20",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-b:a", "192k",
                "-ac", "2",
                "-ar", "44100",
                "-movflags", "+faststart",
                str(final_mp4),
            ],
            timeout=180,
        )
    else:
        log("No local music in assets/music/; rendering clean voiceover without synthetic drone.")
        run_ffmpeg(
            [
                "-i", str(joined_vid),
                "-i", str(joined_voice),
                "-t", f"{total_dur:.3f}",
                "-filter_complex",
                f"[0:v]ass='{escaped_ass}',format=yuv420p[vout];"
                f"[1:a]volume=1.05,aresample=44100,apad[aout]",
                "-map", "[vout]",
                "-map", "[aout]",
                "-c:v", "libx264",
                "-profile:v", "high",
                "-level", "4.1",
                "-preset", "fast",
                "-crf", "20",
                "-pix_fmt", "yuv420p",
                "-c:a", "aac",
                "-b:a", "192k",
                "-ac", "2",
                "-ar", "44100",
                "-movflags", "+faststart",
                str(final_mp4),
            ],
            timeout=180,
        )

    return final_mp4


# ==============================================================================
# PUBLICATION SAFETY GATE, VALIDATION & INSTAGRAM GRAPH API PUBLISHING
# ==============================================================================

def verify_publication_safety_gate(story: CandidateStory, scenes: list[StoryScene], video_path: Path) -> None:
    if not story.verified_facts or len(story.verified_facts) < 2:
        raise RuntimeError("Safety gate blocked publish: insufficient verified facts from source.")

    word_count = sum(len(s.narration.split()) for s in scenes)
    if word_count < 60 or word_count > 140:
        raise RuntimeError(f"Safety gate blocked publish: script word count ({word_count}) outside acceptable range.")

    combined_script = " ".join(s.narration.lower() for s in scenes)
    for bad in BANNED_PHRASES:
        if bad in combined_script:
            raise RuntimeError(f"Safety gate blocked publish: banned filler phrase detected ('{bad}').")

    if not video_path.exists() or video_path.stat().st_size < 250_000:
        raise RuntimeError(f"Safety gate blocked publish: output video missing or too small ({video_path}).")

    info = ffprobe_json(video_path)
    streams = info.get("streams", [])
    v_st = [s for s in streams if s.get("codec_type") == "video"]
    a_st = [s for s in streams if s.get("codec_type") == "audio"]
    if not v_st or not a_st:
        raise RuntimeError("Safety gate blocked publish: missing video or audio stream.")

    vw = int(v_st[0].get("width") or 0)
    vh = int(v_st[0].get("height") or 0)
    vcodec = (v_st[0].get("codec_name") or "").lower()
    acodec = (a_st[0].get("codec_name") or "").lower()
    dur = get_media_duration(video_path)

    if (vw, vh) != (W, H) or vcodec != "h264" or acodec != "aac":
        raise RuntimeError(f"Safety gate blocked publish: invalid media encoding ({vw}x{vh}, {vcodec}/{acodec}).")
    if dur < 15.0 or dur > 90.0:
        raise RuntimeError(f"Safety gate blocked publish: duration out of bounds ({dur:.1f}s).")

    log(f"Safety gate passed: {video_path} ({vw}x{vh}, {dur:.1f}s, {word_count} words).")


def _attempt_single_upload_and_publish(
    base_url: str,
    video_path: Path,
    caption: str,
    size: int,
) -> dict[str, Any]:
    create_resp = requests.post(
        f"{base_url}/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
        timeout=60,
    )
    log(f"IG create container: {create_resp.status_code} {create_resp.text}")
    create_resp.raise_for_status()

    cdata = create_resp.json()
    container_id = cdata.get("id")
    upload_url = cdata.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{container_id}"
    if not container_id:
        raise RuntimeError(f"Missing container id from Instagram Graph API: {cdata}")

    with open(video_path, "rb") as fh:
        up_resp = requests.post(
            upload_url,
            headers={
                "Authorization": f"OAuth {IG_TOKEN}",
                "offset": "0",
                "file_size": str(size),
                "Content-Type": "application/octet-stream",
            },
            data=fh,
            timeout=240,
        )
    log(f"IG resumable upload: {up_resp.status_code} {up_resp.text}")
    up_resp.raise_for_status()

    for i in range(30):
        check_budget("ig_poll")
        st_resp = requests.get(
            f"{base_url}/{container_id}",
            params={"fields": "status_code,status", "access_token": IG_TOKEN},
            timeout=30,
        )
        st_resp.raise_for_status()
        st = st_resp.json()
        code = st.get("status_code")
        log(f"IG processing poll {i + 1}: {st}")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {st}")
        time.sleep(8)
    else:
        raise TimeoutError("Timed out waiting for Instagram media processing")

    pub_resp = requests.post(
        f"{base_url}/{IG_USER_ID}/media_publish",
        data={"creation_id": container_id, "access_token": IG_TOKEN},
        timeout=90,
    )
    log(f"IG media_publish: {pub_resp.status_code} {pub_resp.text}")
    pub_resp.raise_for_status()
    return pub_resp.json()


def publish_to_instagram(video_path: Path, caption: str, max_attempts: int = 3) -> dict[str, Any]:
    if not IG_USER_ID or not IG_TOKEN:
        raise RuntimeError("IG_USER_ID and IG_TOKEN are required when DRY_RUN is false.")

    host = "https://graph.instagram.com" if IG_TOKEN.startswith("IG") else "https://graph.facebook.com"
    base_url = f"{host}/{GRAPH_VERSION}"
    size = video_path.stat().st_size

    last_err: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        check_budget("ig_publish_attempt")
        try:
            return _attempt_single_upload_and_publish(base_url, video_path, caption, size)
        except Exception as exc:
            last_err = exc
            log(f"IG publish attempt {attempt}/{max_attempts} failed ({host}/{GRAPH_VERSION}): {exc}")
            if attempt < max_attempts:
                time.sleep(3.0 * attempt)

    assert last_err is not None
    raise last_err


# ==============================================================================
# MAIN ENTRYPOINT
# ==============================================================================

def main() -> None:
    log("THE CHRONO ARCHIVE — Research-First Documentary Bot starting.")
    if not DRY_RUN and (not IG_USER_ID or not IG_TOKEN):
        raise RuntimeError("Missing IG_USER_ID or IG_TOKEN.")

    history = load_history()

    if EXPLICIT_TOPIC:
        clean_t = " ".join(EXPLICIT_TOPIC.split()).strip()
        wiki_hit = _fetch_wikipedia_page_text(clean_t)
        body = wiki_hit[0] if wiki_hit else f"Investigative notes on {clean_t} and its place in watchmaking."
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", body) if len(s.strip()) > 35][:4] or [clean_t]
        story = CandidateStory(
            title=clean_t[:140],
            url="explicit://topic",
            source_name="Manual TOPIC Input",
            snippet=body[:300],
            full_text=body,
            corroborated=bool(wiki_hit),
            corroboration_note="explicit topic lookup" if wiki_hit else "single-input explicit topic",
            verified_facts=sents,
            arc=_detect_story_arc(CandidateStory(title=clean_t, url="explicit://topic", source_name="Manual", full_text=body)),
            score=10.0,
        )
    else:
        story = select_best_story(history)

    scenes = build_story_script(story)
    if len(scenes) < 3:
        raise RuntimeError("Script generation produced fewer than 3 scenes.")

    assign_scene_visual_queries(scenes)
    caption = build_caption(story, scenes)

    temp_dir = Path(tempfile.mkdtemp(prefix="chrono_doc_"))
    try:
        audio_dir = temp_dir / "audio"
        media_dir = temp_dir / "media"
        ass_path = temp_dir / "captions.ass"
        staged_mp4 = temp_dir / "staged_reel.mp4"

        synthesize_voices(scenes, audio_dir)
        write_captions_ass(scenes, ass_path)
        assets = select_scene_media(scenes, story, history, media_dir)
        log_attribution_manifest(story, assets)

        render_final_reel(
            scenes=scenes,
            assets=assets,
            ass_path=ass_path,
            work_dir=temp_dir,
            final_mp4=staged_mp4,
        )

        verify_publication_safety_gate(story, scenes, staged_mp4)

        OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(staged_mp4, OUTPUT_PATH)
        verify_publication_safety_gate(story, scenes, OUTPUT_PATH)

        fp = _story_fp(story.title, story.url)
        seen_fps = list(history.get("seen_story_fps") or [])
        if fp not in seen_fps:
            seen_fps.append(fp)
        history["seen_story_fps"] = seen_fps

        subj_list = list(history.get("recent_subjects") or [])
        subj_list.extend(_extract_subject_tokens(f"{story.title} {story.full_text[:400]}"))
        history["recent_subjects"] = subj_list

        media_list = list(history.get("recent_media_ids") or [])
        for a in assets:
            if a.asset_id and not a.asset_id.startswith("card_"):
                media_list.append(a.asset_id)
        history["recent_media_ids"] = media_list

        save_history(history)

        if DRY_RUN:
            log(f"DRY_RUN enabled: validated Reel saved at {OUTPUT_PATH} without publishing.")
            return

        result = publish_to_instagram(OUTPUT_PATH, caption)
        log(f"Published Reel successfully. Media ID: {result.get('id')}")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
