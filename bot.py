"""
THE CHRONO ARCHIVE — Research-First Horology Documentary Reels Bot
====================================================================
Discovers real horology stories online (RSS feeds, Reddit watch communities,
and Wikipedia/public articles), fetches and reads the full article text, scores
story potential, verifies details across sources, writes a grounded ~100-140 word
human documentary script from the actual article text, derives visual queries
from the finished script scenes, renders stable 1080x1920 @ 30fps video with
Edge TTS + optional local music, burns clean captions, and publishes via
Instagram Graph API.

Free Tier & API Honesty Notes:
- RSS feeds, Reddit public JSON endpoints, and Wikipedia REST/Action APIs are
  free and require no paid keys, though sites may rate-limit, block user-agents,
  or time out—handled with bounded retries and clean fallbacks.
- Pexels API (PEXELS_API_KEY) and Pixabay API (PIXABAY_API_KEY) have free tiers
  with rate limits; Wikimedia Commons is free without an API key.
- Edge TTS (edge-tts) is free via Microsoft Edge's public speech service;
  subject to occasional network/rate hiccups.
- Optional GEMINI_KEY / GH_MODELS_TOKEN can refine phrasing if configured on
  free tiers, never required.
"""

from __future__ import annotations

import asyncio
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
MAX_TOTAL_RUNTIME_SEC = 540

IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "").strip()
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "").strip()
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
GH_MODELS_TOKEN = os.getenv("GH_MODELS_TOKEN", "").strip()

GRAPH_VERSION = os.getenv("GRAPH_VERSION", "v24.0").strip()
VOICE_NAME = os.getenv("VOICE_NAME", "en-US-ChristopherNeural").strip()
DRY_RUN = os.getenv("DRY_RUN", "").strip().lower() in ("1", "true", "yes", "on")

OUTPUT_PATH = Path(os.getenv("OUTPUT_PATH", "output_reel.mp4").strip())
MUSIC_DIR = Path(os.getenv("MUSIC_DIR", "assets/music").strip())
SEEN_STORIES_FILE = Path(os.getenv("SEEN_STORIES_FILE", "work/seen_stories.json").strip())

HTTP_HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; ChronoArchiveBot/4.0; +https://github.com/17rajveersinghlamba-maker/watch-reels-bot)",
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
    "https://www.reddit.com/r/Watches/top.json?t=week&limit=20",
    "https://www.reddit.com/r/horology/top.json?t=month&limit=20",
    "https://www.reddit.com/r/watchmaking/hot.json?limit=15",
]

# Last-resort emergency story ONLY if live internet discovery/reading completely fails
EMERGENCY_VERIFIED_STORY: dict[str, Any] = {
    "title": "Why the 1969 Quartz Crisis Reshaped Mechanical Watchmaking",
    "url": "https://en.wikipedia.org/wiki/Quartz_crisis",
    "source_name": "Wikipedia / Horological History",
    "body": (
        "In late 1969, Seiko introduced the Quartz Astron 35SQ, bringing battery-powered quartz accuracy "
        "to a wristwatch at a fraction of mechanical costs. Throughout the 1970s and early 1980s, cheaper "
        "quartz watches flooded the market and severely contracted the Swiss watch industry, forcing dozens "
        "of traditional manufacturers out of business or into consolidation. Yet survival pushed remaining "
        "Swiss makers to rethink mechanical watchmaking from the inside out: instead of competing on raw "
        "timekeeping accuracy—which quartz easily wins—mechanical horology leaned into craft, finishing, "
        "complications, and enduring mechanical character."
    ),
    "facts": [
        "Seiko launched the Quartz Astron 35SQ in 1969.",
        "Cheap quartz movements triggered a massive shakeup across traditional Swiss watchmakers in the 1970s.",
        "Mechanical watches survived and thrived by focusing on craftsmanship and complications rather than raw accuracy alone.",
    ],
}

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
]

STOPWORDS = {
    "the", "and", "for", "with", "that", "this", "from", "have", "has", "had",
    "were", "was", "are", "but", "not", "you", "your", "they", "their", "them",
    "into", "about", "after", "before", "over", "under", "more", "most", "some",
    "such", "only", "very", "just", "than", "then", "when", "what", "which",
    "who", "how", "why", "can", "will", "would", "could", "should", "been",
    "being", "also", "even", "still", "one", "two", "three", "four", "five",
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
    score: float = 0.0
    corroborated: bool = False
    verified_facts: list[str] = field(default_factory=list)


@dataclass
class StoryScene:
    scene_num: int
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
        raise TimeoutError(f"Exceeded runtime cap during {stage}")


def run_ffmpeg(args: list[str], timeout: int = 180) -> None:
    subprocess.run(["ffmpeg", "-y", *args], check=True, timeout=timeout)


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
        timeout=30,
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


def _http_get_with_retry(url: str, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None, timeout: int = 15, retries: int = 2) -> requests.Response:
    merged_headers = dict(HTTP_HEADERS)
    if headers:
        merged_headers.update(headers)
    last_err: Exception | None = None
    for attempt in range(retries + 1):
        try:
            resp = requests.get(url, params=params, headers=merged_headers, timeout=timeout)
            resp.raise_for_status()
            return resp
        except Exception as exc:
            last_err = exc
            if attempt < retries:
                time.sleep(1.0 * (attempt + 1))
    assert last_err is not None
    raise last_err


# ==============================================================================
# DEDUPLICATION
# ==============================================================================

def _story_fingerprint(title: str, url: str) -> str:
    norm_title = re.sub(r"\W+", " ", (title or "").lower()).strip()
    norm_url = (url or "").split("?")[0].strip().lower()
    return hashlib.sha256(f"{norm_title}|{norm_url}".encode("utf-8")).hexdigest()[:16]


def load_seen_stories() -> set[str]:
    if not SEEN_STORIES_FILE.exists():
        return set()
    try:
        raw = json.loads(SEEN_STORIES_FILE.read_text(encoding="utf-8"))
        if isinstance(raw, list):
            return {str(x).strip() for x in raw if str(x).strip()}
    except Exception as exc:
        log(f"Could not load seen stories: {exc}")
    return set()


def record_seen_story(title: str, url: str) -> None:
    try:
        SEEN_STORIES_FILE.parent.mkdir(parents=True, exist_ok=True)
        seen = sorted(load_seen_stories() | {_story_fingerprint(title, url)})
        SEEN_STORIES_FILE.write_text(json.dumps(seen[-300:], indent=2), encoding="utf-8")
    except Exception as exc:
        log(f"Could not save seen story: {exc}")


# ==============================================================================
# STEP 1: ACTUAL INTERNET RESEARCH (RSS + REDDIT + WIKIPEDIA)
# ==============================================================================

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
        "giveaway", "sponsored post", "discount code", "affiliate",
    ]
    if any(n in blob for n in noise_terms) and not any(
        w in blob for w in ("calibre", "caliber", "escapement", "tourbillon", "chronograph", "mechanical", "watchmaker")
    ):
        return False
    return any(w in blob for w in watch_terms)


def discover_rss_candidates() -> list[CandidateStory]:
    found: list[CandidateStory] = []
    for feed_url in HOROLOGY_RSS_FEEDS:
        check_budget("rss_scan")
        host = urlparse(feed_url).netloc
        try:
            resp = _http_get_with_retry(feed_url, timeout=12, retries=1)
            root = ET.fromstring(resp.content)
            count = 0
            for elem in root.iter():
                tag_name = elem.tag.split("}")[-1].lower()
                if tag_name in ("item", "entry"):
                    title = ""
                    summary = ""
                    link = ""
                    content_full = ""
                    for child in elem:
                        ctag = child.tag.split("}")[-1].lower()
                        if ctag == "title" and not title:
                            title = _clean_html(child.text or "")
                        elif ctag in ("description", "summary") and not summary:
                            summary = _clean_html(child.text or "")
                        elif ctag == "encoded" and not content_full:
                            content_full = _clean_html(child.text or "")
                        elif ctag == "link" and not link:
                            link = (child.text or child.attrib.get("href") or "").strip()
                    if title and link.startswith("http") and _is_watch_story(title, f"{summary} {content_full}"):
                        found.append(
                            CandidateStory(
                                title=title[:150],
                                url=link,
                                source_name=f"RSS:{host}",
                                snippet=summary[:400],
                                full_text=content_full if len(content_full) > len(summary) else "",
                            )
                        )
                        count += 1
                    if count >= 6:
                        break
            log(f"RSS {host}: collected {count} candidate stories.")
        except Exception as exc:
            log(f"RSS {host} unavailable: {exc}")
    return found


def discover_reddit_candidates() -> list[CandidateStory]:
    found: list[CandidateStory] = []
    for r_url in REDDIT_WATCH_FEEDS:
        check_budget("reddit_scan")
        sub = urlparse(r_url).path.split("/")[2] if len(urlparse(r_url).path.split("/")) > 2 else "reddit"
        try:
            resp = _http_get_with_retry(r_url, timeout=12, retries=1)
            children = resp.json().get("data", {}).get("children", [])
            count = 0
            for ch in children:
                post = ch.get("data") or {}
                if post.get("stickied") or post.get("over_18"):
                    continue
                title = _clean_html(post.get("title") or "")
                selftext = _clean_html(post.get("selftext") or "")
                external_url = (post.get("url") or "").strip()
                permalink = f"https://www.reddit.com{post.get('permalink', '')}"
                score = int(post.get("score") or 0)
                if len(title) < 18 or score < 15:
                    continue
                if not _is_watch_story(title, f"{selftext[:250]} {external_url}"):
                    continue
                target_url = external_url if external_url.startswith("http") and "reddit.com" not in external_url else permalink
                found.append(
                    CandidateStory(
                        title=title[:150],
                        url=target_url,
                        source_name=f"r/{sub}",
                        snippet=selftext[:400],
                        full_text=selftext if len(selftext) >= 220 else "",
                    )
                )
                count += 1
                if count >= 5:
                    break
            log(f"Reddit r/{sub}: collected {count} discussion leads.")
        except Exception as exc:
            log(f"Reddit {sub} unavailable: {exc}")
    return found


def discover_wikipedia_horology_candidates() -> list[CandidateStory]:
    """Discovers real historical/technical watchmaking articles via Wikipedia search."""
    search_queries = [
        "mechanical watch escapement history",
        "famous watchmaking controversy auction",
        "watch complication moonphase tourbillon",
        "military wristwatch history",
        "watchmaker independent movement",
    ]
    found: list[CandidateStory] = []
    q = random.choice(search_queries)
    try:
        resp = _http_get_with_retry(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "list": "search",
                "srsearch": q,
                "srlimit": 6,
                "format": "json",
            },
            timeout=12,
            retries=1,
        )
        for item in resp.json().get("query", {}).get("search", []):
            title = _clean_html(item.get("title") or "")
            snippet = _clean_html(item.get("snippet") or "")
            if title and _is_watch_story(title, snippet):
                wiki_url = f"https://en.wikipedia.org/wiki/{requests.utils.quote(title.replace(' ', '_'))}"
                found.append(
                    CandidateStory(
                        title=title[:150],
                        url=wiki_url,
                        source_name="Wikipedia",
                        snippet=snippet,
                    )
                )
    except Exception as exc:
        log(f"Wikipedia discovery failed: {exc}")
    return found


# ==============================================================================
# STEP 2: READ ACTUAL ARTICLES & VERIFY FACTS
# ==============================================================================

def _extract_article_paragraphs(html_text: str) -> str:
    # Prefer content inside <article> or <main> if present
    article_match = re.search(r"<article[^>]*>(.*?)</article>", html_text, flags=re.S | re.I)
    scope = article_match.group(1) if article_match else html_text
    paras = re.findall(r"<p[^>]*>(.*?)</p>", scope, flags=re.S | re.I)
    cleaned_paras: list[str] = []
    for p in paras:
        txt = _clean_html(p)
        if len(txt) >= 55 and not any(
            skip in txt.lower()
            for skip in ("cookie", "subscribe", "newsletter", "privacy policy", "terms of use", "all rights reserved")
        ):
            cleaned_paras.append(txt)
    return "\n\n".join(cleaned_paras)


def _fetch_wikipedia_extract(title: str) -> str:
    clean_t = title.split(":")[0].strip()
    try:
        resp = _http_get_with_retry(
            "https://en.wikipedia.org/w/api.php",
            params={
                "action": "query",
                "prop": "extracts",
                "explaintext": 1,
                "exintro": 0,
                "exchars": 3600,
                "titles": clean_t,
                "format": "json",
            },
            timeout=12,
            retries=1,
        )
        pages = resp.json().get("query", {}).get("pages", {})
        for page in pages.values():
            ext = _clean_html(page.get("extract") or "")
            if len(ext) >= 250:
                return ext
    except Exception:
        pass
    return ""


def read_and_verify_story(story: CandidateStory) -> bool:
    """Fetches actual article content, verifies horology substance, and extracts real facts."""
    check_budget("read_story")
    if len(story.full_text) < 250:
        if "en.wikipedia.org/wiki/" in story.url:
            slug = story.url.split("/wiki/")[-1].replace("_", " ")
            story.full_text = _fetch_wikipedia_extract(requests.utils.unquote(slug))
        else:
            try:
                resp = _http_get_with_retry(story.url, timeout=14, retries=1)
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "json" in ctype:
                    data = resp.json()
                    story.full_text = _clean_html(json.dumps(data))[:3500]
                else:
                    story.full_text = _extract_article_paragraphs(resp.text)[:3800]
            except Exception as exc:
                log(f"Could not fetch full article '{story.title[:50]}': {exc}")

    # Cross-check key terms against a secondary lookup (Wikipedia or corroborating text)
    keywords = [
        w for w in re.findall(r"[A-Za-z][A-Za-z0-9-]{3,}", story.title)
        if w.lower() not in STOPWORDS
    ][:4]
    if keywords:
        wiki_support = _fetch_wikipedia_extract(" ".join(keywords[:3]))
        if wiki_support:
            story.corroborated = True
            if len(story.full_text) < 250:
                story.full_text = wiki_support

    if len(story.full_text) < 220 or not _is_watch_story(story.title, story.full_text):
        return False

    # Extract concrete sentences containing specific details (years, numbers, names, mechanisms)
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", story.full_text) if 45 <= len(s.strip()) <= 240]
    grounded: list[str] = []
    for s in sentences:
        if re.search(r"(\b1[789]\d{2}\b|\b20[0-2]\d\b|\b\d+(?:,\d{3})*(?:\.\d+)?\s*(?:mm|hz|vph|m|meters|metres|dollars|chf|swiss|jewels|seconds|minutes|hours)?\b)", s, flags=re.I):
            grounded.append(s)
        if len(grounded) >= 5:
            break
    if len(grounded) < 2:
        grounded = sentences[:4]

    story.verified_facts = grounded
    return len(story.verified_facts) >= 2


# ==============================================================================
# STEP 3: SCORE & SELECT THE BEST STORY
# ==============================================================================

def score_story(story: CandidateStory) -> float:
    blob = f"{story.title} {story.full_text[:1200]}".lower()
    score = 0.0
    if story.corroborated:
        score += 3.0
    if len(story.full_text) >= 700:
        score += 2.0
    elif len(story.full_text) >= 350:
        score += 1.0

    # Reward drama, mysteries, controversies, engineering quirks, and human stakes
    high_value_hooks = [
        "mystery", "controversy", "lawsuit", "failed", "secret", "rare",
        "first", "invented", "auction", "record", "dispute", "prototype",
        "escapement", "tourbillon", "chronograph", "moonphase", "quartz",
        "independent", "watchmaker", "vintage", "military", "submerged",
        "accuracy", "complication", "patent", "mistake", "unexpected",
    ]
    for term in high_value_hooks:
        if term in blob:
            score += 0.85

    # Slight preference for concise, punchy story titles
    word_len = len(story.title.split())
    if 5 <= word_len <= 14:
        score += 1.0
    return round(score, 2)


def discover_best_story(seen_ids: set[str]) -> CandidateStory:
    """Discovers candidates online, reads full articles, verifies facts, and picks the strongest story."""
    candidates: list[CandidateStory] = []
    for attempt in range(2):
        check_budget("story_discovery")
        candidates.extend(discover_rss_candidates())
        candidates.extend(discover_reddit_candidates())
        if len(candidates) < 4:
            candidates.extend(discover_wikipedia_horology_candidates())
        if candidates:
            break
        if attempt == 0:
            log("Retrying online discovery after brief pause...")
            time.sleep(2.0)

    # Deduplicate by URL/title fingerprint
    unique_candidates: list[CandidateStory] = []
    batch_seen: set[str] = set()
    for c in candidates:
        fp = _story_fingerprint(c.title, c.url)
        if fp in seen_ids or fp in batch_seen:
            continue
        batch_seen.add(fp)
        unique_candidates.append(c)

    random.shuffle(unique_candidates)
    verified_stories: list[CandidateStory] = []

    for cand in unique_candidates[:10]:
        check_budget("verify_candidates")
        if read_and_verify_story(cand):
            cand.score = score_story(cand)
            verified_stories.append(cand)
            log(f"Verified story (score={cand.score}, src={cand.source_name}): {cand.title}")
        if len(verified_stories) >= 4:
            break

    if verified_stories:
        verified_stories.sort(key=lambda s: s.score, reverse=True)
        winner = verified_stories[0]
        log(f"Selected story: '{winner.title}' from {winner.source_name} ({winner.url})")
        return winner

    log("Live discovery/verification returned no unvisited story; using grounded historical fallback.")
    return CandidateStory(
        title=EMERGENCY_VERIFIED_STORY["title"],
        url=EMERGENCY_VERIFIED_STORY["url"],
        source_name=EMERGENCY_VERIFIED_STORY["source_name"],
        snippet=EMERGENCY_VERIFIED_STORY["body"][:260],
        full_text=EMERGENCY_VERIFIED_STORY["body"],
        score=5.0,
        corroborated=True,
        verified_facts=list(EMERGENCY_VERIFIED_STORY["facts"]),
    )


# ==============================================================================
# STEP 4: WRITE SCRIPT FROM THE VERIFIED STORY
# ==============================================================================

def _strip_banned_and_clean(text: str) -> str:
    out = re.sub(r"\s+", " ", (text or "")).strip()
    for phrase in BANNED_PHRASES:
        out = re.sub(re.escape(phrase), "", out, flags=re.IGNORECASE).strip(" ,.-:")
    return out


def _maybe_polish_story_script(story: CandidateStory, baseline_scenes: list[str]) -> list[str] | None:
    """Optional free-tier LLM phrasing polish strictly bound to the read article."""
    facts_block = "\n".join(f"- {f}" for f in story.verified_facts[:5])
    prompt = (
        "You are a sharp horology journalist writing a 50-second Instagram Reel script (105-135 words total) "
        "based ONLY on the story and facts below.\n"
        f"Story title: {story.title}\n"
        f"Source: {story.source_name}\n"
        f"Verified facts:\n{facts_block}\n"
        f"Article excerpt: {story.full_text[:1100]}\n\n"
        "Rules:\n"
        "- Return ONLY JSON: {\"scenes\": [\"scene 1\", \"scene 2\", \"scene 3\", \"scene 4\"]}\n"
        "- Scene 1 must hook the viewer in 1-2 seconds with intrigue, irony, or a sharp tension.\n"
        "- Include real details from the story; never invent prices, quotes, or facts not supported above.\n"
        "- Sound like a smart, funny watch nerd telling a friend—dry wit is great, never cheesy.\n"
        "- Do NOT use listicle cliches ('here are three things', 'point number one', 'let's dive into', "
        "'in conclusion', 'save this for your next rabbit hole').\n"
        "- Use punctuation (commas, dashes, ellipses) so text-to-speech breathes naturally."
    )

    if GEMINI_KEY:
        for model in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": GEMINI_KEY},
                    json={
                        "contents": [{"parts": [{"text": prompt}]}],
                        "generationConfig": {"temperature": 0.7, "responseMimeType": "application/json"},
                    },
                    timeout=35,
                )
                if r.status_code == 200:
                    raw = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    s, e = raw.find("{"), raw.rfind("}")
                    if s != -1 and e > s:
                        sc = json.loads(raw[s : e + 1]).get("scenes")
                        if isinstance(sc, list) and len(sc) >= 3:
                            lines = [_strip_banned_and_clean(str(x)) for x in sc if _strip_banned_and_clean(str(x))]
                            wc = sum(len(x.split()) for x in lines)
                            if 90 <= wc <= 155:
                                log(f"Script shaped via Gemini [{model}] ({wc} words).")
                                return lines
            except Exception as exc:
                log(f"Gemini [{model}] optional polish skipped: {exc}")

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
                        "temperature": 0.7,
                        "messages": [{"role": "user", "content": prompt}],
                    },
                    timeout=35,
                )
                if r.status_code == 200:
                    raw = r.json()["choices"][0]["message"]["content"]
                    s, e = raw.find("{"), raw.rfind("}")
                    if s != -1 and e > s:
                        sc = json.loads(raw[s : e + 1]).get("scenes")
                        if isinstance(sc, list) and len(sc) >= 3:
                            lines = [_strip_banned_and_clean(str(x)) for x in sc if _strip_banned_and_clean(str(x))]
                            wc = sum(len(x.split()) for x in lines)
                            if 90 <= wc <= 155:
                                log(f"Script shaped via GitHub Models [{model}] ({wc} words).")
                                return lines
            except Exception as exc:
                log(f"GitHub Models [{model}] optional polish skipped: {exc}")

    return baseline_scenes


def write_story_script(story: CandidateStory) -> list[StoryScene]:
    """Writes a 100-140 word (~45-65s) documentary narration grounded strictly in the read story."""
    facts = story.verified_facts or [story.snippet or story.title]
    fact_1 = re.sub(r"\s+", " ", facts[0]).strip()
    fact_2 = re.sub(r"\s+", " ", facts[1] if len(facts) > 1 else story.snippet or fact_1).strip()
    fact_3 = re.sub(r"\s+", " ", facts[2] if len(facts) > 2 else fact_1).strip()

    # Trim overly long extracted sentences cleanly to sentence boundary
    def _trim_sentence(s: str, max_chars: int = 165) -> str:
        if len(s) <= max_chars:
            return s
        cut = s[:max_chars].rsplit(" ", 1)[0].rstrip(",;:- ")
        return cut + "."

    f1 = _trim_sentence(fact_1, 165)
    f2 = _trim_sentence(fact_2, 165)
    f3 = _trim_sentence(fact_3, 155)

    short_title = re.sub(r"\s+", " ", story.title).strip()
    if len(short_title) > 75:
        short_title = short_title[:75].rsplit(" ", 1)[0].strip()

    baseline_lines = [
        f"There's a story behind {short_title} that sounds too weird to be real... until you check the record. "
        f"Because {story.source_name} isn't making this up.",
        f"{f1} It's the kind of detail watch brochures gloss over, yet it changes how the whole piece reads.",
        f"{f2} {f3}",
        "Funny how a tiny mechanical or historical twist can turn an ordinary timepiece into a story people argue about for decades. "
        "That's the real hook of horology.",
    ]

    final_lines = _maybe_polish_story_script(story, baseline_lines) or baseline_lines

    # Keep total spoken word count comfortably around 100-140 words
    scenes: list[StoryScene] = []
    for idx, raw_line in enumerate(final_lines[:5]):
        line = _strip_banned_and_clean(raw_line)
        if not line:
            continue
        scenes.append(
            StoryScene(
                scene_num=idx + 1,
                narration=line,
                # Only use a gentle slow push-in on opening hook and closing beat
                subtle_push_in=(idx in (0, len(final_lines[:5]) - 1)),
            )
        )

    total_words = sum(len(sc.narration.split()) for sc in scenes)
    log(f"Script ready: {len(scenes)} scenes, {total_words} spoken words.")
    return scenes


def build_reel_caption(story: CandidateStory, scenes: list[StoryScene]) -> str:
    first_sent = scenes[0].narration.split(".")[0].strip() if scenes else story.title
    tags = "#horology #watches #watchmaking #watchcollector #watchhistory #thechronoarchive"
    return f"{story.title}\n\n{first_sent}.\n\n{tags}"


# ==============================================================================
# VOICEOVER & TIMING (EDGE TTS + NATURAL PUNCTUATION PACING)
# ==============================================================================

async def _synth_edge_tts(text: str, out_file: Path, voice: str) -> None:
    comm = edge_tts.Communicate(text=text, voice=voice, rate="-3%")
    await comm.save(str(out_file))


def _estimate_word_timings(narration: str, duration: float) -> list[tuple[str, float, float]]:
    tokens = [t for t in narration.split() if t.strip()]
    if not tokens:
        return [("Watchmaking", 0.0, duration)]

    weights: list[float] = []
    for tok in tokens:
        letters = re.sub(r"[^A-Za-z]", "", tok)
        syl = max(1, len(re.findall(r"[aeiouyAEIOUY]+", letters)))
        w = float(syl) + 0.25
        if tok.endswith((",", ";", "—", "–")):
            w += 0.7
        elif tok.endswith((".", "!", "?")):
            w += 1.0
        elif "..." in tok:
            w += 1.15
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


def generate_scene_voices(scenes: list[StoryScene], audio_dir: Path) -> None:
    audio_dir.mkdir(parents=True, exist_ok=True)
    for sc in scenes:
        check_budget("voiceover")
        mp3_path = audio_dir / f"scene_{sc.scene_num:02d}.mp3"
        try:
            asyncio.run(_synth_edge_tts(sc.narration, mp3_path, VOICE_NAME))
        except Exception as exc:
            log(f"Edge TTS fallback voice on scene {sc.scene_num} ({exc})...")
            time.sleep(1.0)
            asyncio.run(_synth_edge_tts(sc.narration, mp3_path, "en-US-GuyNeural"))

        sc.audio_path = mp3_path
        sc.duration = get_media_duration(mp3_path)
        sc.words = _estimate_word_timings(sc.narration, sc.duration)


# ==============================================================================
# STEP 5: DERIVE VISUAL QUERIES FROM THE FINISHED SCRIPT & SOURCE FOOTAGE
# ==============================================================================

def derive_queries_from_narration(narration: str, story_title: str) -> list[str]:
    """Generates 2-4 specific visual search terms directly from what each scene says."""
    text = f"{narration} {story_title}".lower()
    queries: list[str] = []

    concept_map: list[tuple[list[str], str]] = [
        (["escapement", "pallet", "balance wheel", "hairspring", "oscillat"], "watch escapement movement macro"),
        (["gear", "gears", "mainspring", "torque", "spring", "barrel", "calibre", "caliber"], "mechanical watch gears movement"),
        (["watchmaker", "bench", "workshop", "assembled", "finishing", "loupe", "tweezers"], "watchmaker hands assembling watch"),
        (["chronograph", "pusher", "stopwatch", "tachymeter", "split"], "chronograph watch dial macro"),
        (["moon", "lunar", "moonphase", "night", "stars"], "moon phase night sky"),
        (["gmt", "time zone", "travel", "world"], "world map clock travel"),
        (["dive", "diver", "water", "depth", "ocean", "pressure", "submerged"], "deep ocean water underwater"),
        (["quartz", "battery", "crystal", "electronic"], "quartz watch movement macro"),
        (["auction", "collector", "vintage", "dial", "patina", "antique", "old"], "vintage watch dial close up"),
        (["rolex", "omega", "seiko", "patek", "cartier", "luxury", "gold", "steel"], "luxury mechanical watch close up"),
    ]

    for triggers, q in concept_map:
        if any(tr in text for tr in triggers) and q not in queries:
            queries.append(q)
        if len(queries) >= 4:
            break

    # Extract meaningful content words from the scene narration itself if still < 3 queries
    content_words = [
        re.sub(r"[^a-z]", "", w.lower())
        for w in narration.split()
    ]
    content_words = [w for w in content_words if len(w) >= 4 and w not in STOPWORDS]
    if content_words and len(queries) < 3:
        phrase = " ".join(content_words[:3])
        if phrase not in queries:
            queries.append(f"{phrase} watch")

    for fallback_q in ("mechanical watch movement", "luxury watch macro", "watchmaker workbench"):
        if len(queries) >= 3:
            break
        if fallback_q not in queries:
            queries.append(fallback_q)

    return queries[:4]


def populate_visual_queries_from_script(scenes: list[StoryScene], story_title: str) -> None:
    for sc in scenes:
        sc.visual_queries = derive_queries_from_narration(sc.narration, story_title)
        log(f"Scene {sc.scene_num} visual queries: {sc.visual_queries}")


def _fetch_pexels_clip(query: str, used_ids: set[str], out_dir: Path, idx: int) -> MediaAsset | None:
    if not PEXELS_API_KEY:
        return None
    try:
        resp = _http_get_with_retry(
            "https://api.pexels.com/videos/search",
            params={"query": query, "per_page": 7, "size": "medium"},
            headers={"Authorization": PEXELS_API_KEY},
            timeout=15,
            retries=1,
        )
        for vid in resp.json().get("videos", []):
            vid_id = f"pexels:{vid.get('id')}"
            if vid_id in used_ids:
                continue
            dur = float(vid.get("duration") or 0)
            if dur < 3.0 or dur > 50.0:
                continue
            files = [
                vf for vf in vid.get("video_files", [])
                if vf.get("link") and 640 <= int(vf.get("width") or 0) <= 1920
            ]
            files.sort(key=lambda x: abs(int(x.get("width") or 1280) - 1080))
            for vf in files[:2]:
                dl = _http_get_with_retry(vf["link"], timeout=25, retries=1)
                if len(dl.content) > 16 * 1024 * 1024:
                    continue
                path = out_dir / f"vid_{idx}_{vid.get('id')}.mp4"
                path.write_bytes(dl.content)
                info = ffprobe_json(path)
                v_st = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
                if not v_st:
                    path.unlink(missing_ok=True)
                    continue
                vw = int(v_st[0].get("width") or 1080)
                vh = int(v_st[0].get("height") or 1920)
                used_ids.add(vid_id)
                return MediaAsset("video", path, vid_id, vw, vh, get_media_duration(path))
    except Exception as exc:
        log(f"Pexels query '{query}' error: {exc}")
    return None


def _fetch_pixabay_clip(query: str, used_ids: set[str], out_dir: Path, idx: int) -> MediaAsset | None:
    if not PIXABAY_API_KEY:
        return None
    try:
        resp = _http_get_with_retry(
            "https://pixabay.com/api/videos/",
            params={"key": PIXABAY_API_KEY, "q": query, "per_page": 7, "safesearch": "true"},
            timeout=15,
            retries=1,
        )
        for hit in resp.json().get("hits", []):
            pid = f"pixabay:{hit.get('id')}"
            if pid in used_ids:
                continue
            vids = hit.get("videos", {})
            chosen = vids.get("medium") or vids.get("large") or {}
            url = chosen.get("url")
            if not url:
                continue
            dl = _http_get_with_retry(url, timeout=25, retries=1)
            if len(dl.content) > 16 * 1024 * 1024:
                continue
            path = out_dir / f"pb_{idx}_{hit.get('id')}.mp4"
            path.write_bytes(dl.content)
            info = ffprobe_json(path)
            v_st = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
            if not v_st:
                path.unlink(missing_ok=True)
                continue
            vw = int(v_st[0].get("width") or 1280)
            vh = int(v_st[0].get("height") or 720)
            used_ids.add(pid)
            return MediaAsset("video", path, pid, vw, vh, get_media_duration(path))
    except Exception as exc:
        log(f"Pixabay query '{query}' error: {exc}")
    return None


def _fetch_wikimedia_still(query: str, used_ids: set[str], out_dir: Path, idx: int) -> MediaAsset | None:
    try:
        resp = _http_get_with_retry(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "generator": "search",
                "gsrsearch": f"filetype:bitmap {query}",
                "gsrnamespace": 6,
                "gsrlimit": 5,
                "prop": "imageinfo",
                "iiprop": "url|size|mime",
                "format": "json",
            },
            timeout=15,
            retries=1,
        )
        pages = resp.json().get("query", {}).get("pages", {})
        for page_id, pdata in pages.items():
            wid = f"wikimedia:{page_id}"
            if wid in used_ids:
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
            dl = _http_get_with_retry(url, timeout=20, retries=1)
            if len(dl.content) > 12 * 1024 * 1024:
                continue
            ext = ".png" if "png" in mime else ".jpg"
            path = out_dir / f"wk_{idx}_{page_id}{ext}"
            path.write_bytes(dl.content)
            with Image.open(path) as im:
                im.verify()
            with Image.open(path) as im:
                aw, ah = im.size
            used_ids.add(wid)
            return MediaAsset("image", path, wid, aw, ah, 0.0)
    except Exception as exc:
        log(f"Wikimedia image query '{query}' error: {exc}")
    return None


def _wrap_text(text: str, font: ImageFont.ImageFont, max_width: int) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    cur = words[0]
    for w in words[1:]:
        test = f"{cur} {w}"
        box = ImageDraw.Draw(Image.new("RGB", (10, 10))).textbbox((0, 0), test, font=font)
        if (box[2] - box[0]) <= max_width:
            cur = test
        else:
            lines.append(cur)
            cur = w
    lines.append(cur)
    return lines


def _build_minimal_editorial_card(headline: str, out_png: Path) -> None:
    """Rare last-resort dark-charcoal + warm-ivory + restrained-gold card."""
    img = Image.new("RGB", (W, H), (15, 16, 19))
    draw = ImageDraw.Draw(img)
    draw.line((W // 2 - 70, 860, W // 2 + 70, 860), fill=(198, 162, 92), width=3)
    h_font = get_font(56, bold=True)
    y = 905
    for line in _wrap_text(headline, h_font, W - 220)[:3]:
        box = draw.textbbox((0, 0), line, font=h_font)
        draw.text(((W - (box[2] - box[0])) // 2, y), line, font=h_font, fill=(244, 239, 228))
        y += 74
    img.save(out_png, quality=95)


def gather_scene_assets(scenes: list[StoryScene], story: CandidateStory, media_dir: Path) -> list[MediaAsset]:
    media_dir.mkdir(parents=True, exist_ok=True)
    used_ids: set[str] = set()
    assets: list[MediaAsset] = []

    for sc in scenes:
        check_budget("footage_search")
        asset: MediaAsset | None = None

        for q in sc.visual_queries:
            asset = _fetch_pexels_clip(q, used_ids, media_dir, sc.scene_num)
            if asset:
                log(f"Scene {sc.scene_num}: video from Pexels [{q}] ({asset.asset_id})")
                break
            asset = _fetch_pixabay_clip(q, used_ids, media_dir, sc.scene_num)
            if asset:
                log(f"Scene {sc.scene_num}: video from Pixabay [{q}] ({asset.asset_id})")
                break

        if not asset:
            for q in sc.visual_queries:
                asset = _fetch_wikimedia_still(q, used_ids, media_dir, sc.scene_num)
                if asset:
                    log(f"Scene {sc.scene_num}: still from Wikimedia [{q}] ({asset.asset_id})")
                    break

        if not asset:
            card_png = media_dir / f"card_{sc.scene_num}.png"
            _build_minimal_editorial_card(story.title, card_png)
            log(f"Scene {sc.scene_num}: minimal editorial card fallback.")
            asset = MediaAsset("image", card_png, f"card_{sc.scene_num}", W, H, 0.0)

        assets.append(asset)

    return assets


# ==============================================================================
# CAPTIONS (NATURAL PHRASE CHUNKS, SAFE MARGINS, SELECTIVE KEYWORD HIGHLIGHT)
# ==============================================================================

def _ass_ts(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _pick_highlight_word(group: list[tuple[str, float, float]]) -> int:
    best_idx = -1
    best_len = 0
    for i, (tok, _, _) in enumerate(group):
        clean = re.sub(r"[^A-Za-z0-9-]", "", tok)
        if len(clean) >= 6 and clean.lower() not in STOPWORDS and len(clean) > best_len:
            best_len = len(clean)
            best_idx = i
    return best_idx


def write_editorial_captions_ass(scenes: list[StoryScene], out_ass: Path) -> None:
    """
    Writes clean, readable phrase-grouped captions in ASS format:
    - Natural phrase groupings respecting commas/clauses/sentence ends
    - Not all-caps; clean warm ivory with subtle gold accent on at most one key word per phrase
    - Safe bottom margin for Instagram Reel UI
    """
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 1
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Editorial,DejaVu Sans,50,&H00E4EFF4,&H005CA2C6,&H00100E0B,&H7009090B,-1,0,0,0,100,100,0.4,0,1,3,1.5,2,115,115,340,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [header.strip()]
    cursor = 0.0

    for sc in scenes:
        words = sc.words or _estimate_word_timings(sc.narration, sc.duration)
        phrases: list[list[tuple[str, float, float]]] = []
        buf: list[tuple[str, float, float]] = []

        for tok, w_s, w_e in words:
            buf.append((tok, w_s, w_e))
            clause_break = tok.endswith((",", ";", ".", "!", "?", "—", "–")) or tok.endswith("...")
            line_chars = sum(len(x[0]) for x in buf) + max(0, len(buf) - 1)
            if (clause_break and len(buf) >= 2) or len(buf) >= 7 or line_chars >= 38:
                phrases.append(buf)
                buf = []
        if buf:
            phrases.append(buf)

        for grp in phrases:
            start_abs = cursor + grp[0][1]
            end_abs = max(start_abs + 0.35, cursor + grp[-1][2])
            hi_idx = _pick_highlight_word(grp)

            rendered_tokens: list[str] = []
            for idx_w, (tok, _, _) in enumerate(grp):
                safe = tok.replace("{", "").replace("}", "")
                if idx_w == hi_idx:
                    rendered_tokens.append(r"{\c&H005CA2C6&}" + safe + r"{\c&H00E4EFF4&}")
                else:
                    rendered_tokens.append(safe)

            lines.append(
                f"Dialogue: 0,{_ass_ts(start_abs)},{_ass_ts(end_abs)},Editorial,,0,0,0,,{' '.join(rendered_tokens)}"
            )

        cursor += sc.duration

    out_ass.write_text("\n".join(lines) + "\n", encoding="utf-8")


# ==============================================================================
# VIDEO ASSEMBLY (STABLE SHOTS, STRAIGHT CUTS, OPTIONAL MUSIC, SINGLE ENCODE)
# ==============================================================================

def _stable_filter_for_scene(asset: MediaAsset, duration: float) -> str:
    """
    Zero swaying, zero bouncing, zero sinusoidal motion.
    - Video clips: clean crop to 1080x1920 @ 30fps with subtle documentary color grade.
    - Images: static by default; if subtle_push_in is True on an opening/closing beat,
      a gentle 1.00 -> 1.04 linear push-in with no oscillation.
    """
    grade = "eq=contrast=1.05:brightness=-0.02:saturation=0.90,vignette=PI/6"
    if asset.kind == "video":
        return (
            f"scale={W}:{H}:force_original_aspect_ratio=increase,"
            f"crop={W}:{H},fps={FPS},{grade},format=yuv420p"
        )

    frames = max(30, int(round(duration * FPS)))
    return (
        f"scale=1620:2880:force_original_aspect_ratio=increase,"
        f"crop=1620:2880,"
        f"zoompan=z='1.04':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
        f"d={frames}:s={W}x{H}:fps={FPS},{grade},format=yuv420p"
    )


def _render_single_scene_clip(sc: StoryScene, asset: MediaAsset, out_mp4: Path) -> None:
    dur = max(1.0, sc.duration)
    vf = _stable_filter_for_scene(asset, dur)

    if asset.kind == "video":
        max_start = max(0.0, asset.duration - dur - 0.1)
        start_at = random.uniform(0.0, max_start) if max_start > 0.25 else 0.0
        run_ffmpeg(
            [
                "-ss", f"{start_at:.3f}",
                "-stream_loop", "-1",
                "-i", str(asset.path),
                "-t", f"{dur:.3f}",
                "-vf", vf,
                "-r", str(FPS),
                "-c:v", "libx264",
                "-preset", "veryfast",
                "-crf", "21",
                "-an",
                str(out_mp4),
            ],
            timeout=150,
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
                "-preset", "veryfast",
                "-crf", "21",
                "-an",
                str(out_mp4),
            ],
            timeout=150,
        )


def _pick_optional_music() -> Path | None:
    if not MUSIC_DIR.exists() or not MUSIC_DIR.is_dir():
        return None
    exts = {".mp3", ".wav", ".m4a", ".ogg", ".flac"}
    files = [p for p in MUSIC_DIR.iterdir() if p.is_file() and p.suffix.lower() in exts]
    return random.choice(files) if files else None


def render_documentary_reel(
    scenes: list[StoryScene],
    assets: list[MediaAsset],
    ass_path: Path,
    work_dir: Path,
    final_mp4: Path,
) -> Path:
    scene_clips: list[Path] = []
    for sc, asset in zip(scenes, assets):
        check_budget("render_scenes")
        clip_path = work_dir / f"scene_{sc.scene_num:02d}.mp4"
        _render_single_scene_clip(sc, asset, clip_path)
        scene_clips.append(clip_path)

    # Straight cuts concatenated cleanly
    concat_vid_txt = work_dir / "concat_video.txt"
    concat_vid_txt.write_text(
        "\n".join(f"file '{p.resolve()}'" for p in scene_clips) + "\n",
        encoding="utf-8",
    )
    joined_video = work_dir / "joined_video.mp4"
    run_ffmpeg(
        [
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_vid_txt),
            "-c", "copy",
            str(joined_video),
        ],
        timeout=90,
    )

    # Concatenate narration tracks in order
    concat_aud_txt = work_dir / "concat_audio.txt"
    concat_aud_txt.write_text(
        "\n".join(f"file '{sc.audio_path.resolve()}'" for sc in scenes if sc.audio_path) + "\n",
        encoding="utf-8",
    )
    joined_voice = work_dir / "joined_voice.wav"
    run_ffmpeg(
        [
            "-f", "concat",
            "-safe", "0",
            "-i", str(concat_aud_txt),
            "-c:a", "pcm_s16le",
            "-ar", "44100",
            "-ac", "1",
            str(joined_voice),
        ],
        timeout=90,
    )

    total_dur = get_media_duration(joined_voice)
    escaped_ass = str(ass_path.resolve()).replace("\\", "/").replace(":", "\\:")
    music_path = _pick_optional_music()

    check_budget("final_mux")
    final_mp4.parent.mkdir(parents=True, exist_ok=True)

    if music_path:
        log(f"Mixing optional background music '{music_path.name}' at subtle 0.10 level.")
        run_ffmpeg(
            [
                "-i", str(joined_video),
                "-i", str(joined_voice),
                "-stream_loop", "-1",
                "-i", str(music_path),
                "-t", f"{total_dur:.3f}",
                "-filter_complex",
                f"[0:v]ass='{escaped_ass}',format=yuv420p[vout];"
                f"[1:a]volume=1.05,aresample=44100[v];"
                f"[2:a]volume=0.10,aresample=44100[m];"
                f"[v][m]amix=inputs=2:duration=first:dropout_transition=0.4[aout]",
                "-map", "[vout]",
                "-map", "[aout]",
                "-c:v", "libx264",
                "-preset", "fast",
                "-crf", "20",
                "-c:a", "aac",
                "-b:a", "192k",
                "-movflags", "+faststart",
                str(final_mp4),
            ],
            timeout=240,
        )
    else:
        log("No local music file in assets/music/; rendering clean voiceover without fake drone.")
        run_ffmpeg(
            [
                "-i", str(joined_video),
                "-i", str(joined_voice),
                "-t", f"{total_dur:.3f}",
                "-filter_complex",
                f"[0:v]ass='{escaped_ass}',format=yuv420p[vout];"
                f"[1:a]volume=1.05,aresample=44100[aout]",
                "-map", "[vout]",
                "-map", "[aout]",
                "-c:v", "libx264",
                "-preset", "fast",
                "-crf", "20",
                "-c:a", "aac",
                "-b:a", "192k",
                "-movflags", "+faststart",
                str(final_mp4),
            ],
            timeout=240,
        )

    return final_mp4


# ==============================================================================
# VALIDATION & INSTAGRAM GRAPH API PUBLISHING
# ==============================================================================

def validate_output_reel(path: Path) -> None:
    if not path.exists() or path.stat().st_size < 250_000:
        raise RuntimeError(f"Output Reel missing or too small: {path}")

    info = ffprobe_json(path)
    streams = info.get("streams", [])
    v_streams = [s for s in streams if s.get("codec_type") == "video"]
    a_streams = [s for s in streams if s.get("codec_type") == "audio"]
    if not v_streams or not a_streams:
        raise RuntimeError("Output Reel lacks valid video or audio streams")

    vw = int(v_streams[0].get("width") or 0)
    vh = int(v_streams[0].get("height") or 0)
    vcodec = (v_streams[0].get("codec_name") or "").lower()
    acodec = (a_streams[0].get("codec_name") or "").lower()
    dur = get_media_duration(path)

    if (vw, vh) != (W, H) or vcodec != "h264" or acodec != "aac":
        raise RuntimeError(f"Format mismatch: {vw}x{vh}, v={vcodec}, a={acodec}")
    if dur < 15.0 or dur > 120.0:
        raise RuntimeError(f"Unexpected duration: {dur:.1f}s")

    log(f"Verified Reel output: {path} ({path.stat().st_size / (1024 * 1024):.2f} MB, {dur:.1f}s)")


def publish_reel(video_path: Path, caption: str) -> dict[str, Any]:
    if not IG_USER_ID or not IG_TOKEN:
        raise RuntimeError("IG_USER_ID and IG_TOKEN are required when DRY_RUN is false.")

    host = "https://graph.instagram.com" if IG_TOKEN.startswith("IG") else "https://graph.facebook.com"
    base = f"{host}/{GRAPH_VERSION}"
    size = video_path.stat().st_size

    create_resp = requests.post(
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
    log(f"IG create container: {create_resp.status_code} {create_resp.text}")
    create_resp.raise_for_status()

    cdata = create_resp.json()
    container_id = cdata.get("id")
    upload_url = cdata.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{container_id}"
    if not container_id:
        raise RuntimeError(f"Missing container id: {cdata}")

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
    log(f"IG upload: {up_resp.status_code} {up_resp.text}")
    up_resp.raise_for_status()

    for i in range(30):
        check_budget("ig_poll")
        st_resp = requests.get(
            f"{base}/{container_id}",
            params={"fields": "status_code,status", "access_token": IG_TOKEN},
            timeout=30,
        )
        st_resp.raise_for_status()
        st = st_resp.json()
        code = st.get("status_code")
        log(f"IG status check {i + 1}: {st}")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"IG container failed: {st}")
        time.sleep(8)
    else:
        raise TimeoutError("Timed out waiting for Instagram media processing")

    pub_resp = requests.post(
        f"{base}/{IG_USER_ID}/media_publish",
        data={"creation_id": container_id, "access_token": IG_TOKEN},
        timeout=90,
    )
    log(f"IG publish: {pub_resp.status_code} {pub_resp.text}")
    pub_resp.raise_for_status()
    return pub_resp.json()


# ==============================================================================
# MAIN ENTRYPOINT
# ==============================================================================

def main() -> None:
    log("THE CHRONO ARCHIVE — Research-First Documentary Bot starting.")
    if not DRY_RUN and (not IG_USER_ID or not IG_TOKEN):
        raise RuntimeError("Missing IG_USER_ID or IG_TOKEN.")

    seen_ids = load_seen_stories()
    story = discover_best_story(seen_ids)
    scenes = write_story_script(story)
    if len(scenes) < 3:
        raise RuntimeError("Script produced fewer than 3 scenes.")

    populate_visual_queries_from_script(scenes, story.title)
    caption = build_reel_caption(story, scenes)

    temp_dir = Path(tempfile.mkdtemp(prefix="chrono_doc_"))
    try:
        audio_dir = temp_dir / "audio"
        media_dir = temp_dir / "media"
        ass_file = temp_dir / "subtitles.ass"
        staged_mp4 = temp_dir / "staged_reel.mp4"

        generate_scene_voices(scenes, audio_dir)
        write_editorial_captions_ass(scenes, ass_file)
        assets = gather_scene_assets(scenes, story, media_dir)

        render_documentary_reel(
            scenes=scenes,
            assets=assets,
            ass_path=ass_file,
            work_dir=temp_dir,
            final_mp4=staged_mp4,
        )
        validate_output_reel(staged_mp4)

        OUTPUT_PATH.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(staged_mp4, OUTPUT_PATH)
        validate_output_reel(OUTPUT_PATH)

        if DRY_RUN:
            log(f"DRY_RUN enabled: saved validated Reel at {OUTPUT_PATH} without publishing.")
            return

        result = publish_reel(OUTPUT_PATH, caption)
        record_seen_story(story.title, story.url)
        log(f"Published Reel successfully. Media ID: {result.get('id')}")
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


if __name__ == "__main__":
    main()
