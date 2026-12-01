#!/usr/bin/env python3
"""THE CHRONO ARCHIVE — Research-first watch Reel generator."""

import atexit as _ca_atexit
import base64
from datetime import datetime as _ca_dt, timedelta as _ca_td, timezone as _ca_tz
import hashlib
import html
from html.parser import HTMLParser
import io
import json
import json as _ca_json
import logging
import os
import os as _ca_os
from pathlib import Path, Path as _ca_Path
import random as _ca_rng
import re
import re as _ca_re
import shutil
import subprocess
import time
from urllib.parse import urljoin, urlparse
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw, ImageFont, ImageOps, ImageStat
import requests
import requests as _ca_req


class MissingSceneImageError(RuntimeError):
    """Raised when a scene has no real image or falls back to a backdrop card."""


class BackdropUsedError(MissingSceneImageError):
    """Raised specifically when make_backdrop is triggered for a scene."""


def _ca_log(msg, *args):
    print(f"[chrono-viral] {msg % args if args else msg}", flush=True)


def _ca_clean(val):
    s = _ca_re.sub(r"<[^>]+>", " ", str(val or ""))
    return _ca_re.sub(r"\s+", " ", s).strip()


def _ca_parse_ts(ts_str):
    if not ts_str:
        return None
    try:
        dt = _ca_dt.fromisoformat(str(ts_str).replace("Z", "+00:00"))
        return dt.replace(tzinfo=_ca_tz.utc) if dt.tzinfo is None else dt.astimezone(_ca_tz.utc)
    except Exception:
        return None


def _ca_get_creds():
    user_id = (globals().get("IG_USER_ID") or _ca_os.getenv("IG_USER_ID", "")).strip()
    token = (
        globals().get("IG_TOKEN")
        or _ca_os.getenv("IG_TOKEN", "")
        or _ca_os.getenv("IG_ACCESS_TOKEN", "")
    ).strip().strip('"').strip("'")
    base = (
        globals().get("GRAPH_API_BASE")
        or _ca_os.getenv("GRAPH_API_BASE", "https://graph.facebook.com/v27.0")
    ).rstrip("/")
    return user_id, token, base


def _ca_get_accounts():
    raw = globals().get("VIRAL_ACCOUNTS") or _ca_os.getenv("VIRAL_ACCOUNTS", "teddybaldassarre")
    items = list(raw) if isinstance(raw, (list, tuple, set)) else str(raw or "").split(",")
    cleaned = []
    for u in items:
        acct = str(u or "").strip().lstrip("@").lower()
        if acct and acct not in cleaned:
            cleaned.append(acct)
    return cleaned or ["teddybaldassarre"]


def _ca_fetch_json(url, params=None, timeout=25):
    session = globals().get("SESSION")
    try:
        resp = session.get(url, params=params, timeout=timeout) if session else _ca_req.get(url, params=params, timeout=timeout)
        if not resp.ok:
            _ca_log("HTTP %s for %s: %s", resp.status_code, url, resp.text[:240])
            return None
        return resp.json()
    except Exception as exc:
        _ca_log("Request error for %s: %s", url, exc)
        return None


def _ca_download_bytes(url, timeout=20):
    if not url:
        return None
    session = globals().get("SESSION")
    try:
        resp = session.get(url, timeout=timeout) if session else _ca_req.get(url, timeout=timeout)
        if not resp.ok or not resp.content or len(resp.content) < 4000:
            return None
        return resp.content
    except Exception as exc:
        _ca_log("Download error (%s): %s", str(url)[:120], exc)
        return None


def _ca_extract_post_images(item, token, base_url):
    urls = []
    children_block = item.get("children") or {}
    children = children_block.get("data") if isinstance(children_block, dict) else []
    if isinstance(children, list) and children:
        for child in children:
            if isinstance(child, dict) and str(child.get("media_type") or "").upper() == "IMAGE":
                m_url = child.get("media_url") or child.get("thumbnail_url") or ""
                if m_url and m_url not in urls:
                    urls.append(m_url)
        if not urls and item.get("id") and token:
            ch_data = _ca_fetch_json(
                f"{base_url}/{item['id']}/children",
                params={"fields": "id,media_type,media_url,thumbnail_url", "access_token": token},
                timeout=20,
            )
            for child in (ch_data or {}).get("data") or []:
                if isinstance(child, dict) and str(child.get("media_type") or "").upper() == "IMAGE":
                    m_url = child.get("media_url") or child.get("thumbnail_url") or ""
                    if m_url and m_url not in urls:
                        urls.append(m_url)
    if str(item.get("media_type") or "").upper() == "IMAGE":
        m_url = item.get("media_url") or item.get("thumbnail_url") or ""
        if m_url and m_url not in urls:
            urls.append(m_url)
    return urls


def get_top_6mo_content(usernames=None, months=6, limit_per_account=35):
    user_id, token, base_url = _ca_get_creds()
    if not user_id or not token:
        return {"reels": [], "posts": []}
    targets = _ca_get_accounts() if usernames is None else [
        str(u).strip().lstrip("@").lower() for u in usernames if str(u).strip()
    ]
    cutoff = _ca_dt.now(_ca_tz.utc) - _ca_td(days=int(max(1, months) * 30.44))
    reels, posts, seen_ids = [], [], set()

    for username in targets:
        fields = (
            f"business_discovery.username({username}){{"
            "followers_count,media_count,"
            f"media.limit({limit_per_account}){{"
            "id,caption,media_type,media_product_type,media_url,"
            "thumbnail_url,permalink,timestamp,like_count,comments_count,view_count,"
            "children{id,media_type,media_url,thumbnail_url}"
            "}}"
        )
        data = _ca_fetch_json(f"{base_url}/{user_id}", params={"fields": fields, "access_token": token}, timeout=25)
        bd = (data or {}).get("business_discovery")
        if not isinstance(bd, dict):
            continue
        for item in ((bd.get("media") or {}).get("data")) or []:
            if not isinstance(item, dict):
                continue
            media_id = str(item.get("id") or "")
            if media_id and media_id in seen_ids:
                continue
            if media_id:
                seen_ids.add(media_id)
            dt = _ca_parse_ts(item.get("timestamp"))
            if dt is not None and dt < cutoff:
                continue
            views = int(item.get("view_count") or 0)
            likes = int(item.get("like_count") or 0)
            comments = int(item.get("comments_count") or 0)
            score = views + (likes * 4) + (comments * 12)
            m_type = str(item.get("media_type") or "").upper()
            m_prod = str(item.get("media_product_type") or "").upper()
            permalink = str(item.get("permalink") or "")
            is_reel = m_prod == "REELS" or (m_type == "VIDEO" and "/reel/" in permalink.lower())
            img_urls = [] if is_reel else _ca_extract_post_images(item, token, base_url)
            if not is_reel and not img_urls:
                continue
            entry = {
                "id": media_id,
                "username": username,
                "caption": str(item.get("caption") or ""),
                "media_type": m_type,
                "media_product_type": m_prod,
                "media_url": str(item.get("media_url") or item.get("thumbnail_url") or ""),
                "image_urls": img_urls,
                "permalink": permalink,
                "timestamp": str(item.get("timestamp") or ""),
                "views": views,
                "likes": likes,
                "comments": comments,
                "score": score,
            }
            (reels if is_reel else posts).append(entry)

    reels.sort(key=lambda x: x["score"], reverse=True)
    posts.sort(key=lambda x: x["score"], reverse=True)
    return {"reels": reels, "posts": posts}


def remix_post_caption(original_caption, source_username=""):
    clean_orig = _ca_clean(original_caption)
    if not clean_orig:
        return f"Worth another look via @{source_username or 'chronoarchive'}."
    gemini_fn = globals().get("gemini_json")
    if callable(gemini_fn):
        try:
            res = gemini_fn(
                "Rewrite this watch Instagram post caption so it feels fresh, punchy, and original "
                "while keeping the exact watch facts accurate. Do not copy sentences verbatim. "
                f"Keep under 1,200 characters.\n\nORIGINAL CAPTION:\n{clean_orig[:1800]}\n\n"
                'Return ONLY JSON: {"caption": ""}',
                temperature=0.65,
                timeout=25,
            )
            if isinstance(res, dict) and _ca_clean(res.get("caption")):
                return _ca_clean(res["caption"])[:2200]
        except Exception as exc:
            _ca_log("Caption rewrite fallback: %s", exc)
    sentences = [s.strip() for s in _ca_re.split(r"(?<=[.!?])\s+", clean_orig) if s.strip()]
    if len(sentences) > 1:
        return f"Different angle on this one: {' '.join(reversed(sentences[:4]))}"[:2200]
    return f"Quick look at this one: {clean_orig[:1000]}"[:2200]


def _ca_shuffle_order(items):
    seq = list(items or [])
    if len(seq) <= 1:
        return seq
    shift = _ca_rng.randint(1, len(seq) - 1)
    rotated = seq[shift:] + seq[:shift]
    if rotated == seq:
        rotated = list(reversed(seq))
    if len(rotated) >= 3 and _ca_rng.random() < 0.5:
        cand = list(rotated)
        _ca_rng.shuffle(cand)
        if cand != seq:
            return cand
    return rotated


def remix_top_post(post_item, out_dir=None, shuffle_images=True):
    if not isinstance(post_item, dict):
        return {"images": [], "caption": "", "source_post": post_item}
    base_work = globals().get("WORK")
    target_dir = _ca_Path(out_dir) if out_dir else ((_ca_Path(base_work) / "remixed_posts") if base_work else _ca_Path("work/remixed_posts"))
    target_dir.mkdir(parents=True, exist_ok=True)
    urls = list(post_item.get("image_urls") or [])
    ordered_urls = _ca_shuffle_order(urls) if shuffle_images else urls
    saved_paths = []
    for idx, url in enumerate(ordered_urls, 1):
        raw = _ca_download_bytes(url, timeout=20)
        if not raw:
            continue
        ext = ".jpg"
        low_url = url.lower().split("?")[0]
        for cand_ext in (".png", ".webp", ".jpeg", ".jpg"):
            if low_url.endswith(cand_ext):
                ext = ".jpg" if cand_ext == ".jpeg" else cand_ext
                break
        out_file = target_dir / f"post_{post_item.get('id', 'item')}_{idx}{ext}"
        try:
            out_file.write_bytes(raw)
            saved_paths.append(str(out_file))
        except Exception as exc:
            _ca_log("Failed saving image %s: %s", out_file, exc)
    result = {
        "id": post_item.get("id", ""),
        "username": post_item.get("username", ""),
        "permalink": post_item.get("permalink", ""),
        "score": post_item.get("score", 0),
        "images": saved_paths,
        "caption": remix_post_caption(post_item.get("caption", ""), post_item.get("username", "")),
    }
    try:
        (target_dir / "latest_remixed_post.json").write_text(_ca_json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    except Exception:
        pass
    return result


def run_6mo_viral_pipeline(usernames=None, months=6, remix_count=1):
    try:
        found = get_top_6mo_content(usernames=usernames, months=months)
        remixed = [remix_top_post(p, shuffle_images=True) for p in (found.get("posts") or [])[:max(1, int(remix_count))]]
        return {"top": found, "remixed_posts": remixed}
    except Exception as exc:
        _ca_log("Viral pipeline error (non-fatal): %s", exc)
        return {"top": {"reels": [], "posts": []}, "remixed_posts": []}


def _ca_auto_hook_on_exit():
    if globals().get("_CA_ALREADY_RAN"):
        return
    globals()["_CA_ALREADY_RAN"] = True
    if _ca_os.getenv("ENABLE_6MO_VIRAL", "true").strip().lower() == "false":
        return
    user_id, token, _ = _ca_get_creds()
    if user_id and token:
        run_6mo_viral_pipeline()


_ca_atexit.register(_ca_auto_hook_on_exit)

# ============================================================
# CONFIG
# ============================================================

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
REELS = ROOT / "reels"
MUSIC_DIR = ROOT / "music"
USED_FILE = REELS / "used_articles.json"

GEMINI_KEY = (
    os.getenv("GEMINI_KEY", "").strip()
    or os.getenv("GEMINI_API_KEY", "").strip()
)

_env_models = [
    m.strip()
    for m in os.getenv("GEMINI_MODELS", "").split(",")
    if m.strip()
]
_single_model = os.getenv("GEMINI_MODEL", "").strip()

MODELS = list(dict.fromkeys(
    ([_single_model] if _single_model else [])
    + _env_models
    + [
        "gemini-flash-latest",
        "gemini-flash-lite-latest",
    ]
))

FALLBACK_API_KEY = os.getenv("FALLBACK_API_KEY", "").strip()
FALLBACK_BASE_URL = os.getenv("FALLBACK_BASE_URL", "").strip().rstrip("/")
FALLBACK_TEXT_MODEL = os.getenv("FALLBACK_TEXT_MODEL", "openrouter/free").strip()
FALLBACK_VISION_MODEL = os.getenv("FALLBACK_VISION_MODEL", FALLBACK_TEXT_MODEL).strip()

SKIP_GEMINI = os.getenv("SKIP_GEMINI", "false").strip().lower() == "true"
GEMINI_429_COOLDOWN_SEC = float(os.getenv("GEMINI_429_COOLDOWN_SEC", "1800"))

CONTENT_MODE = os.getenv("CONTENT_MODE", "reel").strip().lower()
PUBLISH = os.getenv("PUBLISH", "true").strip().lower() != "false"
REEL_COUNT = max(1, min(10, int(os.getenv("REEL_COUNT", "1"))))
TOPIC_QUERY = os.getenv("TOPIC_QUERY", "").strip()
VOICE_STYLE = os.getenv("VOICE_STYLE", "meme").strip().lower()
if VOICE_STYLE not in {"standard", "human", "meme", "convo", "viral", "shuffle"}:
    VOICE_STYLE = "meme"

MIN_REAL_IMAGES = max(1, min(5, int(os.getenv("MIN_REAL_IMAGES", "3"))))
REQUIRE_ALL_SCENE_IMAGES = os.getenv("REQUIRE_ALL_SCENE_IMAGES", "true").strip().lower() != "false"

WATCH_RSS_FEEDS = [
    ("Hodinkee", "https://www.hodinkee.com/articles/rss.xml"),
    ("Hodinkee", "https://www.hodinkee.com/feed"),
    ("Fratello", "https://www.fratellowatches.com/feed/"),
    ("Worn & Wound", "https://wornandwound.com/feed/"),
    ("Monochrome", "https://monochrome-watches.com/feed/"),
]

WATCH_DISCOVERY_PAGES = [
    ("Hodinkee", "https://www.hodinkee.com/latest"),
    ("Fratello", "https://www.fratellowatches.com/"),
    ("Worn & Wound", "https://wornandwound.com/"),
    ("Monochrome", "https://monochrome-watches.com/"),
]

WATCH_DOMAINS = (
    "hodinkee.com",
    "fratellowatches.com",
    "wornandwound.com",
    "monochrome-watches.com",
)

TTS_VOICE = os.getenv("TTS_VOICE", "en-US-AndrewNeural")
TTS_RATE = os.getenv("TTS_RATE", "+3%")
TTS_PITCH = os.getenv("TTS_PITCH", "-2Hz")
MUSIC_GAIN = float(os.getenv("MUSIC_GAIN", "0.18"))

EDGE_VOICES = list(dict.fromkeys([
    TTS_VOICE,
    "en-US-AndrewNeural",
    "en-US-BrianNeural",
    "en-US-ChristopherNeural",
    "en-US-GuyNeural",
]))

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
XFADE_SEC = 0.16
LOUDNORM = "loudnorm=I=-14:TP=-1.5:LRA=11"

MAX_ARTICLE_TEXT = 18000
MAX_IMAGES_PER_SCENE = 50
MAX_JUDGED_PER_SCENE = 2
VISION_MIN_SCORE = 72

BANNED_AI_WORDS = (
    "timepiece",
    "horological",
    "masterpiece",
    "delve",
    "testament",
    "elevate",
    "stunning",
    "boasts",
    "unveils",
    "craftsmanship",
)

BLOCKED_TOPICS = (
    "enamel",
    "enamel dial",
    "grand feu",
    "cloisonne",
    "champleve",
    "hanhart",
    "mannheim",
    "porchet",
    "sound in the mist",
    "simon brette",
)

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

BOILERPLATE_PHRASES = (
    "talking watches",
    "bring a loupe",
    "related stories",
    "read more",
    "comments",
    "share this article",
)

NON_RASTER_EXTS = (
    ".pdf", ".djvu", ".tif", ".tiff", ".svg", ".webm",
    ".ogg", ".mp3", ".mp4", ".wav", ".flac", ".avi", ".mov",
)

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

GEMINI_COOLDOWN_UNTIL = 0.0

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/129.0.0.0 Safari/537.36"
    ),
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
    value = re.sub(r"\s+", " ", value).strip()
    value = re.sub(r"([a-z])([A-Z])", r"\1 \2", value)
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


def limit_scene(text, max_words=22):
    words = prep_spoken_text(text).split()
    if len(words) <= max_words:
        return " ".join(words)
    cut = " ".join(words[:max_words])
    match = re.match(r"^(.*[.!?])\s", cut + " ")
    if match and len(match.group(1).split()) >= 7:
        return match.group(1)
    return cut.rstrip(",;:-") + "."


def sanitize_human_words(text):
    cleaned = prep_spoken_text(text)
    replacements = {
        "timepiece": "watch",
        "timepieces": "watches",
        "horological": "watch",
        "masterpiece": "standout",
        "delve": "look",
        "testament": "proof",
        "elevate": "push",
        "stunning": "sharp",
        "boasts": "has",
        "unveils": "drops",
        "craftsmanship": "build",
    }
    for bad, good in replacements.items():
        cleaned = re.sub(r"\b" + re.escape(bad) + r"\b", good, cleaned, flags=re.I)
    return re.sub(r"\s+", " ", cleaned).strip()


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


def is_blocked_niche_text(text):
    normalized = clean_text(text).lower()
    if not normalized:
        return False
    return any(term in normalized for term in BLOCKED_TOPICS)


def is_boilerplate_or_ad_text(text):
    normalized = clean_text(text).lower()
    if not normalized:
        return True
    if any(term in normalized for term in AD_TERMS):
        return True
    if any(phrase in normalized for phrase in BOILERPLATE_PHRASES):
        return True
    marketing_patterns = (
        r"\bbacked by\b.{0,100}\b(insurance|insurtech|marine|axa)\b",
        r"\bno matter where your adventures take you\b",
        r"\bprotect.{0,50}(jewelry|jewellery|watches)\b",
        r"\bclick here to\b",
        r"\bdownload our app\b",
        r"\bjoin our mailing list\b",
    )
    return any(re.search(pattern, normalized) for pattern in marketing_patterns)


def clean_article_text(text):
    paragraphs = []
    for paragraph in str(text or "").splitlines():
        paragraph = clean_text(paragraph)
        if len(paragraph) < 35 or is_boilerplate_or_ad_text(paragraph):
            continue
        paragraphs.append(paragraph)
    return "\n\n".join(paragraphs)[:MAX_ARTICLE_TEXT]


def build_caption(title, source_name=""):
    clean_title = clean_text(title)
    clean_src = clean_text(source_name)
    if clean_title and clean_src:
        return f"{clean_title} — {clean_src}"
    return clean_title or clean_src or "THE CHRONO ARCHIVE"


def _gemini_available():
    if SKIP_GEMINI or not GEMINI_KEY:
        return False
    return time.monotonic() >= GEMINI_COOLDOWN_UNTIL


def _has_real_image_content(rgb_image):
    stat = ImageStat.Stat(rgb_image.convert("RGB"))
    # Reject flat/solid/blank cards that lack visual detail.
    return max(stat.stddev) >= 8.0


# ============================================================
# GEMINI + OPENAI-COMPATIBLE FALLBACK
# ============================================================

def call_openai_compatible_fallback(prompt, temperature=0.35, timeout=35, images=None):
    if not (FALLBACK_API_KEY and FALLBACK_BASE_URL):
        return None
    base = FALLBACK_BASE_URL.rstrip("/")
    endpoint = base if base.endswith("/chat/completions") else f"{base}/chat/completions"
    model = (FALLBACK_VISION_MODEL if images else FALLBACK_TEXT_MODEL) or FALLBACK_TEXT_MODEL
    if not model:
        return None

    if images:
        content = [{"type": "text", "text": prompt}]
        for image in images:
            buf = io.BytesIO()
            image.convert("RGB").save(buf, format="JPEG", quality=85)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
    else:
        content = prompt

    headers = {"Authorization": f"Bearer {FALLBACK_API_KEY}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": [{"role": "user", "content": content}], "temperature": temperature}
    try:
        resp = requests.post(endpoint, headers=headers, json=payload, timeout=timeout)
        if not resp.ok:
            log.warning("Fallback API error %s (%s): %s", resp.status_code, model, resp.text[:300])
            return None
        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            return None
        message = choices[0].get("message") or {}
        raw_content = message.get("content", "")
        if isinstance(raw_content, list):
            raw = "".join(part.get("text", "") for part in raw_content if isinstance(part, dict)).strip()
        else:
            raw = str(raw_content or "").strip()
        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
        start, end = raw.find("{"), raw.rfind("}")
        if start < 0 or end < 0:
            return None
        return json.loads(raw[start:end + 1])
    except Exception as exc:
        log.warning("Fallback request failed (%s): %s", model, exc)
        return None


def gemini_json(prompt, temperature=0.35, timeout=30, images=None):
    global GEMINI_COOLDOWN_UNTIL
    effective_timeout = min(timeout, 25)
    parts = [{"text": prompt}]
    if images:
        for image in images:
            buf = io.BytesIO()
            image.convert("RGB").save(buf, format="JPEG", quality=85)
            parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(buf.getvalue()).decode("ascii")}})

    hit_429 = False
    transient_failures = 0

    if _gemini_available():
        for model in MODELS:
            if time.monotonic() < GEMINI_COOLDOWN_UNTIL:
                hit_429 = True
                break
            try:
                response = SESSION.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": GEMINI_KEY},
                    json={
                        "contents": [{"role": "user", "parts": parts}],
                        "generationConfig": {"responseMimeType": "application/json", "temperature": temperature},
                    },
                    timeout=effective_timeout,
                )
                if response.status_code == 404:
                    continue
                if response.status_code == 429:
                    hit_429 = True
                    transient_failures += 1
                    GEMINI_COOLDOWN_UNTIL = time.monotonic() + GEMINI_429_COOLDOWN_SEC
                    log.warning(
                        "Gemini quota/rate limit on %s — backing off %.0fs and using fallback.",
                        model,
                        GEMINI_429_COOLDOWN_SEC,
                    )
                    break
                if response.status_code in (500, 502, 503, 504):
                    transient_failures += 1
                    continue
                if not response.ok:
                    continue
                result_parts = (
                    response.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                )
                raw = "".join(part.get("text", "") for part in result_parts).strip()
                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
                start, end = raw.find("{"), raw.rfind("}")
                if start >= 0 and end >= 0:
                    return json.loads(raw[start:end + 1])
            except requests.exceptions.Timeout:
                transient_failures += 1
            except Exception as exc:
                transient_failures += 1
                log.warning("Gemini request failed (%s): %s", model, exc)

    if hit_429 or transient_failures > 0 or not _gemini_available():
        fallback_result = call_openai_compatible_fallback(prompt, temperature=temperature, timeout=35, images=images)
        if fallback_result is not None:
            return fallback_result
    return None


# ============================================================
# ARTICLE SCRAPER & HISTORY
# ============================================================

def _is_watch_article_link(url):
    parsed = urlparse(str(url or ""))
    netloc = parsed.netloc.lower()
    path = parsed.path.lower()
    if not any(domain in netloc for domain in WATCH_DOMAINS):
        return False
    if any(bad in path for bad in ("/tag/", "/category/", "/author/", "/page/", "/wp-json", "/feed", "/rss", "/login", "/account")):
        return False
    if re.search(r"/20\d{2}/\d{1,2}/", path):
        return True
    segments = [seg for seg in path.split("/") if seg]
    return len(segments) >= 2 and any("-" in seg for seg in segments)


class ArticleParser(HTMLParser):
    SKIP = {"script", "style", "noscript", "svg", "nav", "footer", "aside"}
    RELATED = {"related", "recommended", "trending", "sidebar", "more-from", "most-popular"}
    VOID_TAGS = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self, base_url):
        super().__init__(convert_charrefs=True)
        self.base_url = base_url
        self.skip_stack, self.block_stack = [], []
        self.paragraphs, self.images, self.seen_images, self.links = [], [], set(), []
        self.title = ""
        self.in_p = self.in_h1 = False
        self.paragraph, self.heading = [], []

    def related_attrs(self, attrs):
        blob = " ".join([
            str(attrs.get("class") or ""),
            str(attrs.get("id") or ""),
            str(attrs.get("data-testid") or ""),
            str(attrs.get("aria-label") or ""),
        ]).lower()
        return any(t in blob for t in self.RELATED) or any(t in blob for t in AD_CONTAINER_TERMS)

    def blocked(self):
        return bool(self.skip_stack or self.block_stack)

    def add_image(self, raw_url, context="", hero=False):
        if not raw_url or self.blocked():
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
            self.images.append({"url": url, "meta": clean_text(context + " " + url).lower(), "is_hero": hero})

    def handle_starttag(self, tag, raw_attrs):
        tag = tag.lower()
        attrs = dict(raw_attrs)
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
            self.in_h1, self.heading = True, []
        elif tag == "p":
            self.in_p, self.paragraph = True, []
        elif tag == "meta":
            prop = (attrs.get("property") or attrs.get("name") or "").lower()
            if prop in ("og:image", "twitter:image", "twitter:image:src"):
                self.add_image(attrs.get("content"), attrs.get("alt", ""), True)
            if prop in ("og:title", "twitter:title") and not self.title:
                self.title = clean_text(attrs.get("content"))
        elif tag == "img":
            recent = self.paragraphs[-1][-250:] if self.paragraphs else ""
            context = " ".join([attrs.get("alt", ""), attrs.get("title", ""), attrs.get("class", ""), recent])
            chosen = ""
            for key in ("src", "data-src", "data-lazy-src", "data-original"):
                if attrs.get(key):
                    chosen = attrs[key]
                    break
            srcset = attrs.get("srcset") or attrs.get("data-srcset")
            if srcset:
                choices = [item.strip().split()[0] for item in srcset.split(",") if item.strip()]
                if choices:
                    chosen = choices[-1]
            if chosen:
                self.add_image(chosen, context, hero=("hero" in context.lower()))
        elif tag == "a":
            href = attrs.get("href", "").strip()
            if href:
                full = urljoin(self.base_url, href)
                if _is_watch_article_link(full) and full not in self.links:
                    self.links.append(full)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self.skip_stack:
            if tag in self.skip_stack:
                idx = len(self.skip_stack) - 1 - self.skip_stack[::-1].index(tag)
                self.skip_stack = self.skip_stack[:idx]
            return
        if self.block_stack:
            if tag in self.block_stack:
                idx = len(self.block_stack) - 1 - self.block_stack[::-1].index(tag)
                self.block_stack = self.block_stack[:idx]
            return
        if tag == "h1" and self.in_h1:
            self.in_h1 = False
            self.title = clean_text("".join(self.heading)) or self.title
        elif tag == "p" and self.in_p:
            self.in_p = False
            paragraph = clean_text("".join(self.paragraph))
            if len(paragraph) >= 35 and not is_boilerplate_or_ad_text(paragraph):
                self.paragraphs.append(paragraph)

    def handle_data(self, data):
        if self.blocked():
            return
        if self.in_h1:
            self.heading.append(data)
        if self.in_p:
            self.paragraph.append(data)


def _load_history_state():
    try:
        data = json.loads(USED_FILE.read_text(encoding="utf-8"))
        if isinstance(data, list):
            return {"urls": [str(u) for u in data if u][-400:], "subjects": [], "sources": []}
        if isinstance(data, dict):
            return {
                "urls": [str(u) for u in data.get("urls", []) if u][-400:],
                "subjects": [str(s) for s in data.get("subjects", []) if s][-100:],
                "sources": [str(src) for src in data.get("sources", []) if src][-40:],
            }
    except Exception:
        pass
    return {"urls": [], "subjects": [], "sources": []}


def load_used():
    return set(_load_history_state()["urls"])


def load_recent_subjects():
    return [s.lower() for s in _load_history_state()["subjects"]]


def load_recent_sources():
    return [s.lower() for s in _load_history_state()["sources"]]


def save_used(url, subject="", source_name=""):
    if not url:
        return
    REELS.mkdir(parents=True, exist_ok=True)
    state = _load_history_state()
    urls = list(dict.fromkeys(state["urls"] + [url]))[-400:]
    subjects = list(state["subjects"])
    sources = list(state.get("sources", []))
    clean_subj = clean_text(subject)
    if clean_subj and clean_subj.lower() not in {s.lower() for s in subjects[-20:]}:
        subjects.append(clean_subj)
    subjects = subjects[-100:]
    clean_src = clean_text(source_name)
    if clean_src:
        sources.append(clean_src)
    sources = sources[-40:]
    USED_FILE.write_text(
        json.dumps({"urls": urls, "subjects": subjects, "sources": sources}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )


def _infer_source_name(url, fallback=""):
    if fallback:
        return fallback
    host = urlparse(str(url or "")).netloc.lower()
    mapping = {
        "hodinkee.com": "Hodinkee",
        "fratellowatches.com": "Fratello",
        "wornandwound.com": "Worn & Wound",
        "monochrome-watches.com": "Monochrome",
    }
    for domain, label in mapping.items():
        if domain in host:
            return label
    return host or "Watch publication"


def _parse_feed_entries(xml_bytes, source_name):
    entries = []
    root = ET.fromstring(xml_bytes)
    for item in root.findall(".//item"):
        title = clean_text(item.findtext("title"))
        link = (item.findtext("link") or "").strip()
        description = clean_text(
            item.findtext("description")
            or item.findtext("{http://purl.org/rss/1.0/modules/content/}encoded")
            or ""
        )
        if link:
            entries.append({"title": title or f"{source_name} watch story", "url": link, "summary": description[:2000], "source": source_name})
    atom_ns = {"atom": "http://www.w3.org/2005/Atom"}
    for entry in root.findall(".//atom:entry", atom_ns) + root.findall(".//{http://www.w3.org/2005/Atom}entry"):
        title = clean_text(entry.findtext("atom:title", namespaces=atom_ns) or entry.findtext("{http://www.w3.org/2005/Atom}title"))
        link = ""
        for link_el in entry.findall("atom:link", atom_ns) + entry.findall(".//{http://www.w3.org/2005/Atom}link"):
            href = (link_el.attrib.get("href") or "").strip()
            rel = (link_el.attrib.get("rel") or "alternate").strip()
            if href and rel in ("alternate", ""):
                link = href
                break
        summary = clean_text(
            entry.findtext("atom:summary", namespaces=atom_ns)
            or entry.findtext("atom:content", namespaces=atom_ns)
            or entry.findtext("{http://www.w3.org/2005/Atom}summary")
            or ""
        )
        if link:
            entries.append({"title": title or f"{source_name} watch story", "url": link, "summary": summary[:2000], "source": source_name})
    return entries


def fetch_candidates():
    candidates, seen = [], set()
    per_source_counts = {}
    for source_name, feed_url in WATCH_RSS_FEEDS:
        if per_source_counts.get(source_name, 0) >= 18:
            continue
        try:
            response = SESSION.get(feed_url, headers={"Referer": f"https://{urlparse(feed_url).netloc}/"}, timeout=18)
            if not response.ok:
                continue
            for item in _parse_feed_entries(response.content, source_name):
                link = item["url"]
                if link and link not in seen:
                    seen.add(link)
                    candidates.append(item)
                    per_source_counts[source_name] = per_source_counts.get(source_name, 0) + 1
                    if per_source_counts[source_name] >= 18:
                        break
        except Exception as exc:
            log.warning("RSS error (%s): %s", feed_url, exc)

    for source_name, page_url in WATCH_DISCOVERY_PAGES:
        if per_source_counts.get(source_name, 0) >= 18:
            continue
        try:
            response = SESSION.get(page_url, headers={"Referer": page_url}, timeout=20)
            response.raise_for_status()
            parser = ArticleParser(response.url)
            parser.feed(response.text)
            for link in parser.links[:35]:
                if link not in seen:
                    seen.add(link)
                    candidates.append({"title": f"{source_name} watch article", "url": link, "summary": "", "source": source_name})
                    per_source_counts[source_name] = per_source_counts.get(source_name, 0) + 1
                    if per_source_counts[source_name] >= 18:
                        break
        except Exception as exc:
            log.warning("Discovery error (%s): %s", page_url, exc)

    candidates = [
        c for c in candidates
        if not any(term in f"{c.get('title', '')} {c.get('url', '')}".lower() for term in SKIP_STORY_TERMS)
    ]
    buckets, bucket_order = {}, []
    for cand in candidates:
        src = cand.get("source") or _infer_source_name(cand.get("url", ""))
        if src not in buckets:
            buckets[src] = []
            bucket_order.append(src)
        buckets[src].append(cand)
    interleaved = []
    max_len = max((len(v) for v in buckets.values()), default=0)
    for i in range(max_len):
        for src in bucket_order:
            if i < len(buckets[src]):
                interleaved.append(buckets[src][i])
    return interleaved[:80]


def scrape_article(candidate):
    url = candidate["url"]
    source_name = candidate.get("source") or _infer_source_name(url)
    try:
        response = SESSION.get(url, headers={"Referer": f"https://{urlparse(url).netloc}/"}, timeout=25)
        response.raise_for_status()
        parser = ArticleParser(response.url)
        parser.feed(response.text)
        body = clean_article_text("\n\n".join(parser.paragraphs))
        if len(body) < 200:
            summary = clean_article_text(candidate.get("summary", ""))
            if len(summary) > len(body):
                body = summary
        return {
            "title": parser.title or candidate.get("title") or "Watch story",
            "url": response.url,
            "source": source_name,
            "text": body[:MAX_ARTICLE_TEXT],
            "images": parser.images[:60],
        }
    except Exception as exc:
        log.warning("Article scrape failed (%s): %s", url, exc)
        return {
            "title": candidate.get("title") or "Watch story",
            "url": url,
            "source": source_name,
            "text": clean_article_text(candidate.get("summary", "")),
            "images": [],
        }


# ============================================================
# RESEARCH & SCRIPT GENERATION
# ============================================================

WATCH_BRANDS = (
    "Rolex", "Patek Philippe", "Audemars Piguet", "Vacheron Constantin", "Omega", "Cartier",
    "Tudor", "Seiko", "Grand Seiko", "Citizen", "Casio", "Longines", "IWC", "Breitling",
    "Jaeger-LeCoultre", "Blancpain", "Breguet", "Zenith", "TAG Heuer", "Heuer", "Panerai",
    "Richard Mille", "F.P. Journe", "A. Lange & Söhne", "Hublot", "Chopard", "Piaget",
    "Girard-Perregaux", "Universal Genève", "Universal Geneve", "Hamilton", "Bulova", "Timex", "Doxa", "Anoma",
)


def _find_brands(text):
    return [b for b in WATCH_BRANDS if re.search(r"\b" + re.escape(b) + r"\b", text, re.I)]


def deterministic_research(article):
    text = clean_article_text(article.get("text", ""))
    title = clean_text(article.get("title", ""))
    lead_text = "\n".join([title] + text.splitlines()[:4])
    found_brands = list(dict.fromkeys(_find_brands(lead_text) + _find_brands(f"{title}\n{text}")))
    primary_brand = found_brands[0] if found_brands else ""
    sentences = [
        clean_text(s) for s in re.split(r"(?<=[.!?])\s+", text)
        if len(clean_text(s)) >= 35 and not is_boilerplate_or_ad_text(s)
    ]
    summary = " ".join(sentences[:8])[:1500]
    search_terms = [x for x in (primary_brand, title) + tuple(found_brands[1:3]) if x] or ["watch article"]
    return {
        "article_summary": summary or title,
        "primary_subject": title,
        "brand": primary_brand,
        "model": "",
        "reference": "",
        "dial": "",
        "watch_visual_description": f"{primary_brand} watch from {title}" if primary_brand else title,
        "other_watches": [{"brand": b, "model": "", "reference": "", "description": ""} for b in found_brands[1:8]],
        "people": [],
        "locations": [],
        "visual_facts": sentences[:12],
        "search_terms": search_terms[:6],
    }


def analyze_entire_article(article):
    fallback = deterministic_research(article)
    if not _gemini_available() and not (FALLBACK_API_KEY and FALLBACK_BASE_URL):
        return fallback
    prompt = f"""
Extract only factual watch details supported by this article. Ignore ads and sponsors.
Return JSON only:
{{
 "article_summary":"", "primary_subject":"", "brand":"", "model":"", "reference":"", "dial":"",
 "watch_visual_description":"", "other_watches":[], "people":[], "locations":[], "visual_facts":[], "search_terms":[]
}}
TITLE: {article['title']}
TEXT: {article['text']}
"""
    research = gemini_json(prompt, temperature=0.15, timeout=30)
    if not research:
        return fallback
    for k, v in fallback.items():
        if research.get(k) is None or (k in ("brand", "article_summary", "watch_visual_description") and not clean_text(research.get(k))):
            research[k] = v
    return research


def fallback_script(article, research=None):
    research = research or deterministic_research(article)
    title = clean_text(article.get("title", "Watch story"))
    sentences = [
        clean_text(s) for s in re.split(r"(?<=[.!?])\s+", clean_article_text(article.get("text", "")))
        if len(clean_text(s)) > 25 and not is_boilerplate_or_ad_text(s)
    ]
    hook = limit_scene(title if title.endswith((".", "!", "?")) else f"{title}.", max_words=11)
    body = []
    for s in sentences:
        c = limit_scene(s, max_words=19)
        if c and c not in body and c != hook:
            body.append(c)
        if len(body) == 4:
            break
    while len(body) < 4:
        body.append(limit_scene(f"Details from {title}.", max_words=19))
    lines = [hook] + body[:4]
    views = ["front", "detail", "historical", "back", "environment"]
    hints = ["front dial photograph", "watch dial detail", "editorial watch photograph", "caseback detail", "watch scene"]
    scenes = []
    for i in range(5):
        sc = {"voice": lines[i], "view": views[i], "photo_hint": f"{title} {hints[i]}", "image_search": ""}
        sc["image_search"] = build_scene_query(article, research, sc)
        scenes.append(sc)
    return {"title": title[:80], "caption": build_caption(title, article.get("source", "")), "scenes": scenes}


def _meme_fallback_script(article, research):
    base = fallback_script(article, research)
    subject = " ".join(x for x in (clean_text(research.get("brand", "")), clean_text(research.get("model", ""))) if x) or clean_text(article.get("title", "this watch"))
    lines = [
        limit_scene(f"Yo what kind of {subject} is this?!", max_words=11),
        limit_scene(f"Bro why is nobody talking about {base['scenes'][1]['voice']}", max_words=19),
        limit_scene(f"Wait hold on, {base['scenes'][2]['voice']}", max_words=19),
        limit_scene(f"Ayo what kind of bomboclat move is {base['scenes'][3]['voice']}", max_words=19),
        limit_scene(f"Chat is {subject} cooked or valid? {base['scenes'][4]['voice']}", max_words=19),
    ]
    for i, sc in enumerate(base["scenes"]):
        sc["voice"] = prep_spoken_text(lines[i])
    base["caption"] = f"{base['title']} — meme watch check ({article.get('source', 'The Chrono Archive')})"[:2200]
    return base


def _human_fallback_script(article, research):
    base = fallback_script(article, research)
    subject = " ".join(x for x in (clean_text(research.get("brand", "")), clean_text(research.get("model", ""))) if x) or clean_text(article.get("title", "this watch"))
    lines = [
        limit_scene(f"Okay, look at {subject} for a second.", max_words=11),
        limit_scene(f"Honestly, {base['scenes'][1]['voice']}", max_words=19),
        limit_scene(f"Wait—{base['scenes'][2]['voice']}", max_words=19),
        limit_scene(f"Here is the catch: {base['scenes'][3]['voice']}", max_words=19),
        limit_scene(f"So is {subject} worth it? {base['scenes'][4]['voice']}", max_words=19),
    ]
    for i, sc in enumerate(base["scenes"]):
        sc["voice"] = sanitize_human_words(lines[i])
    return base


def generate_script(article, research, topic_query="", voice_style="meme"):
    style = (voice_style or VOICE_STYLE or "meme").strip().lower()
    if not _gemini_available() and not (FALLBACK_API_KEY and FALLBACK_BASE_URL):
        return _meme_fallback_script(article, research) if style == "meme" else (_human_fallback_script(article, research) if style == "human" else fallback_script(article, research))

    focus = f"Topic focus: {topic_query}\n" if topic_query else ""
    style_note = (
        "Chaotic meme collector energy ('what kind of...', 'cooked or valid?') grounded in the article."
        if style == "meme"
        else "Conversational watch collector narration grounded in the article."
    )
    prompt = f"""
Write a 5-scene horology Reel script in JSON only.
{focus}{style_note}
Rules:
- Exactly 5 scenes. Scene 1 max 11 words; scenes 2-5 max 20 words each.
- view must be front, back, detail, wrist, people, workshop, historical, or environment.
ARTICLE TITLE: {article['title']}
ARTICLE TEXT: {article['text']}
Return ONLY JSON:
{{"title":"","caption":"","scenes":[{{"voice":"","view":"detail","photo_hint":"","image_search":""}}]}}
"""
    data = gemini_json(prompt, temperature=0.75 if style == "meme" else 0.4, timeout=30)
    if not data or not isinstance(data.get("scenes"), list) or len(data["scenes"]) != 5:
        return _meme_fallback_script(article, research) if style == "meme" else fallback_script(article, research)

    valid_views = {"front", "back", "detail", "wrist", "people", "workshop", "historical", "environment"}
    for idx, sc in enumerate(data["scenes"]):
        v = limit_scene(prep_spoken_text(sc.get("voice", "")), max_words=11 if idx == 0 else 20)
        if not v or is_boilerplate_or_ad_text(v):
            return _meme_fallback_script(article, research) if style == "meme" else fallback_script(article, research)
        sc["voice"] = sanitize_human_words(v) if style == "human" else v
        sc["photo_hint"] = clean_text(sc.get("photo_hint", ""))
        sc["image_search"] = clean_text(sc.get("image_search", "")) or build_scene_query(article, research, sc)
        view = clean_text(sc.get("view", "detail")).lower()
        sc["view"] = view if view in valid_views else "detail"

    data["title"] = clean_text(data.get("title")) or article["title"]
    data["caption"] = (clean_text(data.get("caption")) or build_caption(data["title"], article.get("source", "")))[:2200]
    return data


# ============================================================
# SCENE IMAGE SEARCH, VISION CHECK & STRICT BACKDROP GUARD
# ============================================================

def build_scene_query(article, research, scene):
    identity = " ".join(p for p in (clean_text(research.get("brand", "")), clean_text(research.get("model", "")), clean_text(research.get("reference", ""))) if p).strip()
    hint = clean_text(scene.get("photo_hint", ""))
    view = clean_text(scene.get("view", "detail"))
    title = clean_text(article.get("title", ""))
    return " ".join(p for p in (identity or title, hint, view, "watch photograph") if p)


def build_scene_queries(article, research, scene):
    identity = " ".join(p for p in (clean_text(research.get("brand", "")), clean_text(research.get("model", "")), clean_text(research.get("reference", ""))) if p).strip()
    hint = clean_text(scene.get("photo_hint", ""))
    requested = clean_text(scene.get("image_search", ""))
    view = clean_text(scene.get("view", "detail"))
    title = clean_text(article.get("title", ""))
    base = identity or title

    queries = []
    if identity:
        queries.extend([f"{identity} {view} watch photograph", f"{identity} dial close up"])
    if hint:
        queries.append(f"{base} {hint} photograph")
    if requested:
        queries.append(requested)
    queries.append(f"{base} watch editorial photograph")
    for extra in (research.get("search_terms") or [])[:2]:
        if clean_text(extra):
            queries.append(f"{base} {clean_text(extra)} photograph")

    unique, seen = [], set()
    for q in queries:
        q = re.sub(r"\s+", " ", q).strip()
        if q and q.lower() not in seen:
            seen.add(q.lower())
            unique.append(q)
    return unique[:5]


def ddg_image_search(query, limit=6):
    results = []
    try:
        page = SESSION.get("https://duckduckgo.com/", params={"q": query, "iax": "images", "ia": "images"}, timeout=20)
        page.raise_for_status()
        match = re.search(r'vqd=["\']?([^"\']+)["\']?', page.text) or re.search(r"vqd=([^&\"']+)", page.text)
        if not match:
            return results
        resp = SESSION.get(
            "https://duckduckgo.com/i.js",
            params={"l": "us-en", "o": "json", "q": query, "vqd": match.group(1), "f": ",,,,,", "p": "1"},
            headers={"Referer": "https://duckduckgo.com/"},
            timeout=25,
        )
        resp.raise_for_status()
        for item in resp.json().get("results", []):
            image_url = item.get("image") or item.get("url")
            if not image_url or not is_photo_url(image_url):
                continue
            meta = clean_text(" ".join([str(item.get("title", "")), str(item.get("alt", "")), str(item.get("source", "")), str(item.get("url", ""))])).lower()
            results.append({"url": image_url, "meta": meta, "is_hero": False, "source": item.get("url", ""), "search_query": query})
            if len(results) >= limit:
                break
    except Exception as exc:
        log.warning("Image search failed for '%s': %s", query, exc)
    return results


def metadata_score(item, article, research, scene):
    meta = str(item.get("meta") or "").lower()
    score = 50
    if item.get("is_hero"):
        score += 15
    brand = clean_text(research.get("brand", "")).lower()
    if brand and brand in meta:
        score += 20
    if any(bad in meta for bad in BAD_IMAGE_TERMS):
        score -= 40
    return score


def search_scene_images(article, research, scene):
    candidates, seen = [], set()
    for item in article.get("images", []):
        url = item.get("url", "")
        if url and url not in seen:
            seen.add(url)
            candidates.append({"url": url, "meta": clean_text(item.get("meta", "")).lower(), "is_hero": bool(item.get("is_hero")), "source": article.get("url", ""), "search_query": "article image"})
    for q in build_scene_queries(article, research, scene):
        for item in ddg_image_search(q, limit=6):
            url = item.get("url", "")
            if url and url not in seen:
                seen.add(url)
                candidates.append(item)
    candidates.sort(key=lambda it: metadata_score(it, article, research, scene), reverse=True)
    return candidates[:MAX_IMAGES_PER_SCENE]


def judge_image_with_gemini(image, article, research, scene):
    if not (_gemini_available() or (FALLBACK_API_KEY and FALLBACK_BASE_URL)):
        return True, 78
    prompt = (
        f"Score 0-100 how well this image fits a watch Reel scene about {research.get('brand') or article.get('title')}. "
        "Reject collages, watermarks, logos, or blank cards. Return JSON only: {\"score\": 0, \"ok\": false}"
    )
    res = gemini_json(prompt, temperature=0.1, timeout=20, images=[image])
    if not isinstance(res, dict):
        return True, 75
    score = int(res.get("score") or 0)
    ok = bool(res.get("ok")) and score >= VISION_MIN_SCORE
    return ok, score


def make_backdrop(out_path, seed=0):
    """Always raise BackdropUsedError so imageless/backdrop scenes never pass as real photos."""
    raise BackdropUsedError(f"Backdrop blocked for scene output {out_path} (seed={seed})")


def download_scene_image(article, research, scene, out_jpg, used_urls, verified_cache, seed=0):
    candidates = search_scene_images(article, research, scene)
    judged = 0
    for cand in candidates:
        url = cand.get("url", "")
        if not url or url in used_urls:
            continue
        raw = _ca_download_bytes(url, timeout=18)
        if not raw:
            continue
        try:
            im = Image.open(io.BytesIO(raw))
            im.load()
            rgb = im.convert("RGB")
        except Exception:
            continue
        w, h = rgb.size
        if w < 320 or h < 220 or not _has_real_image_content(rgb):
            continue

        digest = hashlib.sha256(raw).hexdigest()
        if digest in verified_cache:
            ok, _ = verified_cache[digest]
            if not ok:
                continue
        elif judged < MAX_JUDGED_PER_SCENE:
            judged += 1
            ok, _ = judge_image_with_gemini(rgb, article, research, scene)
            verified_cache[digest] = (ok, True)
            if not ok:
                continue

        fitted = ImageOps.fit(rgb, (WIDTH, HEIGHT), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
        out_jpg.parent.mkdir(parents=True, exist_ok=True)
        fitted.save(out_jpg, format="JPEG", quality=90)
        used_urls.add(url)
        return url

    make_backdrop(out_jpg, seed=seed)


# ============================================================
# TTS, SMOOTH VIDEO RENDERING & PUBLISH GUARDS
# ============================================================

def _probe_duration(media_path):
    res = run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1", media_path,
    ], timeout=60)
    try:
        return max(1.0, float(res.stdout.strip()))
    except Exception:
        return 4.0


def tts_mp3(text, out_mp3, voice_style=None, rate=None, pitch=None):
    out_mp3 = Path(out_mp3)
    out_mp3.parent.mkdir(parents=True, exist_ok=True)
    spoken = prep_spoken_text(text) or "Watch check."
    use_rate = str(rate if rate is not None else TTS_RATE).strip().strip('"').strip("'")
    use_pitch = str(pitch if pitch is not None else TTS_PITCH).strip().strip('"').strip("'")

    for voice in EDGE_VOICES:
        cmd = [
            "edge-tts",
            "--voice", str(voice),
            "--text", spoken,
            "--write-media", str(out_mp3),
        ]
        if use_rate:
            cmd.append(f"--rate={use_rate}")
        if use_pitch:
            cmd.append(f"--pitch={use_pitch}")

        try:
            run(cmd, timeout=60)
            if out_mp3.exists() and out_mp3.stat().st_size > 1500:
                return out_mp3
        except Exception as exc:
            log.warning("edge-tts failed on %s: %s", voice, exc)

    run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
        "-t", "3.0", "-c:a", "libmp3lame", "-q:a", "4", str(out_mp3),
    ], timeout=60)
    return out_mp3


def render_scene_clip(image_jpg, audio_mp3, out_mp4, duration_sec):
    jpg_path = Path(image_jpg)
    if not jpg_path.exists() or jpg_path.stat().st_size < 4000:
        raise MissingSceneImageError(f"Scene image missing before render: {jpg_path}")
    with Image.open(jpg_path) as check_im:
        if not _has_real_image_content(check_im):
            raise MissingSceneImageError(f"Scene image has no real content before render: {jpg_path}")

    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    dur = max(2.0, float(duration_sec))
    ease = f"(0.5-0.5*cos(PI*min(t/{dur:.3f},1)))"
    vf = (
        f"scale=2160:3840:flags=lanczos,"
        f"crop=w='iw/(1.0+0.07*{ease})':"
        f"h='ih/(1.0+0.07*{ease})':"
        f"x='(iw-ow)/2':"
        f"y='(ih-oh)/2':exact=1,"
        f"scale={WIDTH}:{HEIGHT}:flags=lanczos,fps={FPS},format=yuv420p"
    )
    run([
        "ffmpeg", "-y",
        "-loop", "1", "-i", str(jpg_path),
        "-i", str(audio_mp3),
        "-vf", vf,
        "-t", f"{dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21",
        "-c:a", "aac", "-b:a", "128k",
        "-shortest",
        str(out_mp4),
    ], timeout=180)
    return out_mp4


def concat_clips_with_xfade(clip_paths, out_mp4):
    out_mp4 = Path(out_mp4)
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    if len(clip_paths) == 1:
        shutil.copy2(clip_paths[0], out_mp4)
        return out_mp4

    durations = [_probe_duration(p) for p in clip_paths]
    inputs = []
    for p in clip_paths:
        inputs.extend(["-i", str(p)])

    filter_parts = []
    prev_v = "[0:v]"
    prev_a = "[0:a]"
    offset = max(0.2, durations[0] - XFADE_SEC)

    for i in range(1, len(clip_paths)):
        next_v = f"[{i}:v]"
        next_a = f"[{i}:a]"
        out_v = f"[v{i}]" if i < len(clip_paths) - 1 else "[vout]"
        out_a = f"[a{i}]" if i < len(clip_paths) - 1 else "[aout]"
        filter_parts.append(
            f"{prev_v}{next_v}xfade=transition=fade:duration={XFADE_SEC}:offset={offset:.3f}{out_v}"
        )
        filter_parts.append(f"{prev_a}{next_a}acrossfade=d={XFADE_SEC}{out_a}")
        prev_v, prev_a = out_v, out_a
        if i < len(durations) - 1:
            offset += max(0.2, durations[i] - XFADE_SEC)

    run([
        "ffmpeg", "-y",
        *inputs,
        "-filter_complex", ";".join(filter_parts),
        "-map", "[vout]", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
        "-c:a", "aac", "-b:a", "160k",
        "-movflags", "+faststart",
        str(out_mp4),
    ], timeout=240)
    return out_mp4


def mix_music_and_normalize(video_mp4, final_mp4):
    final_mp4 = Path(final_mp4)
    final_mp4.parent.mkdir(parents=True, exist_ok=True)
    custom_audio = os.getenv("CUSTOM_AUDIO_PATH", "").strip()
    if custom_audio and Path(custom_audio).exists():
        run([
            "ffmpeg", "-y",
            "-i", str(video_mp4),
            "-stream_loop", "-1", "-i", custom_audio,
            "-filter_complex",
            f"[1:a]volume={MUSIC_GAIN}[bg];[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2[a_mix];[a_mix]{LOUDNORM}[a_out]",
            "-map", "0:v", "-map", "[a_out]",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            str(final_mp4),
        ], timeout=240)
        return final_mp4

    music_files = sorted(MUSIC_DIR.glob("*.mp3")) if MUSIC_DIR.exists() else []
    if music_files:
        track = _ca_rng.choice(music_files)
        run([
            "ffmpeg", "-y",
            "-i", str(video_mp4),
            "-stream_loop", "-1", "-i", str(track),
            "-filter_complex",
            f"[1:a]volume={MUSIC_GAIN}[bg];[0:a][bg]amix=inputs=2:duration=first:dropout_transition=2[a_mix];[a_mix]{LOUDNORM}[a_out]",
            "-map", "0:v", "-map", "[a_out]",
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            str(final_mp4),
        ], timeout=240)
    else:
        run([
            "ffmpeg", "-y",
            "-i", str(video_mp4),
            "-af", LOUDNORM,
            "-c:v", "copy",
            "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart",
            str(final_mp4),
        ], timeout=240)
    return final_mp4


def _upload_reel_to_release(reel_path):
    """Upload the finished reel MP4 to the `latest-reel` GitHub release so Graph API can fetch it."""
    if not PUBLIC_REEL_BASE_URL or not GH_TOKEN or not REPO:
        return bool(PUBLIC_REEL_BASE_URL)
    reel_file = Path(reel_path)
    release_url = f"https://uploads.github.com/repos/{REPO}/releases"
    releases_resp = SESSION.get(
        f"https://api.github.com/repos/{REPO}/releases/tags/latest-reel",
        headers={"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json"},
        timeout=25,
    )
    if not releases_resp.ok:
        log.warning("Could not fetch latest-reel release for upload: %s", releases_resp.text[:250])
        return False
    upload_url_template = releases_resp.json().get("upload_url", "")
    if not upload_url_template:
        return False
    upload_base = upload_url_template.split("{")[0]
    upload_resp = SESSION.post(
        f"{upload_base}?name={reel_file.name}",
        headers={
            "Authorization": f"Bearer {GH_TOKEN}",
            "Content-Type": "video/mp4",
            "Accept": "application/vnd.github+json",
        },
        data=reel_file.read_bytes(),
        timeout=90,
    )
    if not upload_resp.ok and upload_resp.status_code != 422:
        log.warning("Release upload failed for %s: %s", reel_file.name, upload_resp.text[:250])
        return False
    return True


def publish_reel_to_instagram(reel_path, caption):
    if not IG_USER_ID or not IG_TOKEN or not PUBLIC_REEL_BASE_URL:
        log.warning("Instagram publish skipped: missing IG_USER_ID, IG_TOKEN, or PUBLIC_REEL_BASE_URL.")
        return False
    _upload_reel_to_release(reel_path)
    video_url = f"{PUBLIC_REEL_BASE_URL}/{Path(reel_path).name}"
    create_resp = SESSION.post(
        f"{GRAPH_API_BASE}/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "access_token": IG_TOKEN,
        },
        timeout=30,
    )
    if not create_resp.ok:
        log.error("IG container creation failed: %s", create_resp.text[:400])
        return False
    container_id = create_resp.json().get("id")
    if not container_id:
        return False

    for _ in range(24):
        status_resp = SESSION.get(
            f"{GRAPH_API_BASE}/{container_id}",
            params={"fields": "status_code", "access_token": IG_TOKEN},
            timeout=20,
        )
        code = (status_resp.json() or {}).get("status_code")
        if code == "FINISHED":
            break
        if code == "ERROR":
            log.error("IG container errored for %s", container_id)
            return False
        time.sleep(5)

    pub_resp = SESSION.post(
        f"{GRAPH_API_BASE}/{IG_USER_ID}/media_publish",
        data={"creation_id": container_id, "access_token": IG_TOKEN},
        timeout=30,
    )
    if not pub_resp.ok:
        log.error("IG media_publish failed: %s", pub_resp.text[:400])
        return False
    log.info("Published reel to Instagram: %s", pub_resp.json().get("id"))
    return True


def safe_publish_reel(reel_path, caption, has_verified_images=True):
    if not PUBLISH:
        log.info("PUBLISH is false; keeping reel local at %s", reel_path)
        return False
    if not has_verified_images:
        log.warning("Blocked publish for %s because reel lacked verified real images.", reel_path)
        return False
    p = Path(reel_path) if reel_path else None
    if not p or not p.exists() or p.stat().st_size < 10000:
        log.warning("Blocked publish: reel missing or too small (%s)", reel_path)
        return False
    return publish_reel_to_instagram(p, caption)


# ============================================================
# REEL PIPELINE
# ============================================================

def _collect_scene_assets(article, research, script, work_dir, used_urls, verified_cache, batch_idx):
    scenes = script.get("scenes") or []
    collected = []
    backdrop_hits = 0

    for idx, scene in enumerate(scenes):
        jpg = work_dir / f"scene_{idx}.jpg"
        mp3 = work_dir / f"scene_{idx}.mp3"
        clip = work_dir / f"scene_{idx}.mp4"

        try:
            img_url = download_scene_image(
                article, research, scene, jpg, used_urls, verified_cache, seed=idx + batch_idx
            )
        except BackdropUsedError as exc:
            backdrop_hits += 1
            log.warning("Scene %d used a backdrop card: %s", idx, exc)
            if REQUIRE_ALL_SCENE_IMAGES:
                raise MissingSceneImageError(f"Scene {idx} fell back to backdrop card.") from exc
            continue

        if not img_url or not jpg.exists() or jpg.stat().st_size < 4000:
            if REQUIRE_ALL_SCENE_IMAGES:
                raise MissingSceneImageError(f"Scene {idx} missing valid image.")
            continue

        tts_mp3(scene["voice"], mp3, voice_style=VOICE_STYLE)
        dur = max(2.4, _probe_duration(mp3) + 0.25)
        render_scene_clip(jpg, mp3, clip, dur)
        collected.append(clip)

    if backdrop_hits > 0 and REQUIRE_ALL_SCENE_IMAGES:
        raise MissingSceneImageError(f"Reel had {backdrop_hits} backdrop scene(s); skipping.")

    if len(collected) < MIN_REAL_IMAGES:
        raise MissingSceneImageError(
            f"Only {len(collected)}/{len(scenes)} real scene clips built (min={MIN_REAL_IMAGES}); skipping."
        )

    return collected


def build_single_reel(candidates, picked_urls, batch_idx=0, total_reels=1):
    used_urls_history = load_used()
    recent_subjects = load_recent_subjects()
    used_image_urls = set()
    verified_cache = {}

    for cand in candidates:
        url = cand.get("url", "")
        if not url or url in picked_urls or url in used_urls_history:
            continue
        if TOPIC_QUERY and TOPIC_QUERY.lower() not in f"{cand.get('title', '')} {cand.get('summary', '')}".lower():
            continue
        if is_blocked_niche_text(f"{cand.get('title', '')} {cand.get('summary', '')}"):
            continue
        if cand.get("title", "").lower() in recent_subjects:
            continue

        picked_urls.add(url)
        article = scrape_article(cand)
        if is_blocked_niche_text(f"{article.get('title', '')}\n{article.get('text', '')[:3000]}"):
            continue

        research = analyze_entire_article(article)
        script = generate_script(article, research, topic_query=TOPIC_QUERY, voice_style=VOICE_STYLE)

        run_id = f"reel_{batch_idx + 1}_{int(time.time())}"
        work_dir = WORK / run_id
        work_dir.mkdir(parents=True, exist_ok=True)

        try:
            clips = _collect_scene_assets(
                article, research, script, work_dir, used_image_urls, verified_cache, batch_idx
            )
            REELS.mkdir(parents=True, exist_ok=True)
            joined = work_dir / "joined.mp4"
            final_mp4 = REELS / f"{run_id}.mp4"

            concat_clips_with_xfade(clips, joined)
            mix_music_and_normalize(joined, final_mp4)
        except MissingSceneImageError:
            shutil.rmtree(work_dir, ignore_errors=True)
            continue

        save_used(article["url"], subject=script.get("title", ""), source_name=article.get("source", ""))
        return {
            "mp4": str(final_mp4),
            "caption": script.get("caption", build_caption(script.get("title", ""), article.get("source", ""))),
            "verified_images": True,
            "source_url": article["url"],
        }

    raise MissingSceneImageError("No candidate article yielded enough verified real images.")


def main():
    try:
        import viral as _viral_mod
        _viral_mod.install(globals())
    except Exception as exc:
        log.warning("viral module not loaded (%s); running built-in style defaults.", exc)

    if CONTENT_MODE == "remix":
        run_6mo_viral_pipeline()
        return

    candidates = fetch_candidates()
    if not candidates:
        raise RuntimeError("No watch article candidates found.")

    picked_urls = set()
    for index in range(REEL_COUNT):
        log.info("GENERATING REEL %d/%d — topic=%r style=%s", index + 1, REEL_COUNT, TOPIC_QUERY, VOICE_STYLE)
        attempts = 0
        while True:
            try:
                reel_info = build_single_reel(candidates, picked_urls, batch_idx=index, total_reels=REEL_COUNT)
                safe_publish_reel(
                    reel_info.get("mp4"),
                    reel_info.get("caption", ""),
                    has_verified_images=bool(reel_info.get("verified_images")),
                )
                break
            except MissingSceneImageError as exc:
                attempts += 1
                log.warning("Skipping reel due to missing/backdrop images (attempt %d): %s", attempts, exc)
                if attempts >= 10:
                    log.error("Could not find a reel with enough real images after %d attempts.", attempts)
                    break


if __name__ == "__main__":
    main()
