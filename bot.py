#!/usr/bin/env python3
"""THE CHRONO ARCHIVE — Research-first watch Reel generator."""

import base64
from datetime import datetime, timezone
import hashlib
import html
from html.parser import HTMLParser
import io
import json
import logging
import os
from pathlib import Path
import random
import re
import subprocess
import time
from urllib.parse import urljoin, urlparse
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps
import requests
import atexit as _ca_atexit
from datetime import datetime as _ca_dt, timedelta as _ca_td, timezone as _ca_tz
import json as _ca_json
import os as _ca_os
from pathlib import Path as _ca_Path
import random as _ca_rng
import re as _ca_re
import requests as _ca_req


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
    if _ca_os.getenv("ENABLE_6MO_VIRAL", "false").strip().lower() != "true":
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

CONTENT_MODE = os.getenv("CONTENT_MODE", "reel").strip().lower()
PUBLISH = os.getenv("PUBLISH", "true").strip().lower() != "false"
REEL_COUNT = max(1, min(10, int(os.getenv("REEL_COUNT", "1"))))
TOPIC_QUERY = os.getenv("TOPIC_QUERY", "").strip()
VOICE_STYLE = os.getenv("VOICE_STYLE", "standard").strip().lower()
if VOICE_STYLE not in {"standard", "human", "meme"}:
    VOICE_STYLE = "standard"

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
TTS_RATE = os.getenv("TTS_RATE", "+6%")
TTS_PITCH = os.getenv("TTS_PITCH", "-1Hz")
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
MAX_JUDGED_PER_SCENE = 8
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

# Excluded over-repeated niche subjects unless explicitly queried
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
    if value is None:
        return ""
    value = html.unescape(str(value))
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


WATCH_TOOL_TERMS = (
    "loupe",
    "magnifying glass",
    "magnifier",
    "eye loupe",
    "jeweler loupe",
    "watchmaker tool",
    "watch tools",
    "spring bar tool",
    "caseback opener",
    "screwdriver set",
    "bench mat",
    "movement holder",
    "bergeon",
)


def is_watch_tool_text(text):
    normalized = clean_text(text).lower()
    if not normalized:
        return False
    return any(term in normalized for term in WATCH_TOOL_TERMS)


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

    return any(
        re.search(pattern, normalized)
        for pattern in marketing_patterns
    )


def clean_article_text(text):
    paragraphs = []

    for paragraph in str(text or "").splitlines():
        paragraph = clean_text(paragraph)

        if len(paragraph) < 35:
            continue

        if is_boilerplate_or_ad_text(paragraph) or is_watch_tool_text(paragraph):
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
    return bool(GEMINI_KEY) and time.monotonic() >= GEMINI_COOLDOWN_UNTIL


# ============================================================
# GEMINI + OPENAI-COMPATIBLE FALLBACK
# ============================================================

def call_openai_compatible_fallback(
    prompt,
    temperature=0.35,
    timeout=35,
    images=None,
):
    if not (FALLBACK_API_KEY and FALLBACK_BASE_URL):
        return None

    base = FALLBACK_BASE_URL.rstrip("/")
    endpoint = (
        base if base.endswith("/chat/completions")
        else f"{base}/chat/completions"
    )

    model = (
        FALLBACK_VISION_MODEL if images else FALLBACK_TEXT_MODEL
    ) or FALLBACK_TEXT_MODEL

    if not model:
        return None

    if images:
        content = [{"type": "text", "text": prompt}]
        for image in images:
            buf = io.BytesIO()
            image.convert("RGB").save(buf, format="JPEG", quality=85)
            b64 = base64.b64encode(buf.getvalue()).decode("ascii")
            content.append({
                "type": "image_url",
                "image_url": {"url": f"data:image/jpeg;base64,{b64}"},
            })
    else:
        content = prompt

    headers = {
        "Authorization": f"Bearer {FALLBACK_API_KEY}",
        "Content-Type": "application/json",
    }

    payload = {
        "model": model,
        "messages": [{"role": "user", "content": content}],
        "temperature": temperature,
    }

    try:
        resp = requests.post(
            endpoint,
            headers=headers,
            json=payload,
            timeout=timeout,
        )
        if not resp.ok:
            log.warning(
                "Fallback API error %s (%s): %s",
                resp.status_code,
                model,
                resp.text[:300],
            )
            return None

        data = resp.json()
        choices = data.get("choices") or []
        if not choices:
            return None

        message = choices[0].get("message") or {}
        raw_content = message.get("content", "")
        if isinstance(raw_content, list):
            raw = "".join(
                part.get("text", "")
                for part in raw_content
                if isinstance(part, dict)
            ).strip()
        else:
            raw = str(raw_content or "").strip()

        raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end < 0:
            log.warning("Fallback model (%s) returned no JSON", model)
            return None

        return json.loads(raw[start:end + 1])

    except Exception as exc:
        log.warning("Fallback request failed (%s): %s", model, exc)
        return None


def gemini_json(prompt, temperature=0.35, timeout=30, images=None):
    """Gemini JSON helper with cooldown on quota limits and fallback support."""
    global GEMINI_COOLDOWN_UNTIL

    effective_timeout = min(timeout, 30)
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

    quota_hits = 0
    transient_failures = 0

    if _gemini_available():
        for model in MODELS:
            try:
                response = SESSION.post(
                    (
                        "https://generativelanguage.googleapis.com/"
                        f"v1beta/models/{model}:generateContent"
                    ),
                    params={"key": GEMINI_KEY},
                    json={
                        "contents": [{"role": "user", "parts": parts}],
                        "generationConfig": {
                            "responseMimeType": "application/json",
                            "temperature": temperature,
                        },
                    },
                    timeout=effective_timeout,
                )

                if response.status_code == 404:
                    log.warning("Gemini model unavailable: %s", model)
                    continue

                if response.status_code == 429:
                    quota_hits += 1
                    transient_failures += 1
                    log.warning(
                        "Gemini quota/rate limit on %s: %s",
                        model,
                        response.text[:1000],
                    )
                    GEMINI_COOLDOWN_UNTIL = time.monotonic() + 60.0
                    break

                if response.status_code in (500, 502, 503, 504):
                    transient_failures += 1
                    log.warning(
                        "Gemini server error %s on %s",
                        response.status_code,
                        model,
                    )
                    continue

                if not response.ok:
                    log.error(
                        "Gemini API error %s on %s: %s",
                        response.status_code,
                        model,
                        response.text[:500],
                    )
                    continue

                result_parts = (
                    response.json()
                    .get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [])
                )

                raw = "".join(
                    part.get("text", "") for part in result_parts
                ).strip()

                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
                start = raw.find("{")
                end = raw.rfind("}")

                if start < 0 or end < 0:
                    log.warning("Gemini returned no JSON for %s", model)
                    continue

                try:
                    return json.loads(raw[start:end + 1])
                except json.JSONDecodeError as exc:
                    log.warning("Invalid Gemini JSON from %s: %s", model, exc)
                    continue

            except requests.exceptions.Timeout:
                transient_failures += 1
                log.warning("Gemini timeout: %s", model)
                continue

            except Exception as exc:
                transient_failures += 1
                log.warning("Gemini request failed (%s): %s", model, exc)
                continue

        if MODELS and quota_hits >= len(MODELS):
            GEMINI_COOLDOWN_UNTIL = time.monotonic() + 45.0

    if transient_failures > 0 or not _gemini_available():
        fallback_result = call_openai_compatible_fallback(
            prompt,
            temperature=temperature,
            timeout=35,
            images=images,
        )
        if fallback_result is not None:
            return fallback_result

    return None


# ============================================================
# ARTICLE SCRAPER & DEDUPLICATION HISTORY
# ============================================================

def _is_watch_article_link(url):
    parsed = urlparse(str(url or ""))
    netloc = parsed.netloc.lower()
    path = parsed.path.lower()

    if not any(domain in netloc for domain in WATCH_DOMAINS):
        return False

    if any(
        bad in path
        for bad in (
            "/tag/", "/category/", "/author/", "/page/",
            "/wp-json", "/feed", "/rss", "/login", "/account",
        )
    ):
        return False

    if re.search(r"/20\d{2}/\d{1,2}/", path):
        return True

    segments = [seg for seg in path.split("/") if seg]
    if len(segments) >= 2 and any("-" in seg for seg in segments):
        return True

    return False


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
                    _is_watch_article_link(full)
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
                and not is_boilerplate_or_ad_text(paragraph)
            ):
                self.paragraphs.append(paragraph)

    def handle_data(self, data):
        if self.blocked() or data is None:
            return

        s = str(data)
        if not s:
            return

        if self.in_h1:
            self.heading.append(s)

        if self.in_p:
            self.paragraph.append(s)


def _load_history_state():
    try:
        data = json.loads(
            USED_FILE.read_text(encoding="utf-8")
        )
        if isinstance(data, list):
            return {
                "urls": [str(u) for u in data if u][-400:],
                "subjects": [],
                "sources": [],
            }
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
    if clean_subj:
        recent_lower = {s.lower() for s in subjects[-20:]}
        if clean_subj.lower() not in recent_lower:
            subjects.append(clean_subj)
    subjects = subjects[-100:]

    clean_src = clean_text(source_name)
    if clean_src:
        sources.append(clean_src)
    sources = sources[-40:]

    payload = json.dumps(
        {
            "urls": urls,
            "subjects": subjects,
            "sources": sources,
        },
        indent=2,
        ensure_ascii=False,
    )
    tmp_used = USED_FILE.with_suffix(".tmp")
    tmp_used.write_text(payload, encoding="utf-8")
    tmp_used.replace(USED_FILE)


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
            entries.append({
                "title": title or f"{source_name} watch story",
                "url": link,
                "summary": description[:2000],
                "source": source_name,
            })

    atom_ns = {"atom": "http://www.w3.org/2005/Atom"}
    for entry in (
        root.findall(".//atom:entry", atom_ns)
        + root.findall(".//{http://www.w3.org/2005/Atom}entry")
    ):
        title = clean_text(
            entry.findtext("atom:title", namespaces=atom_ns)
            or entry.findtext("{http://www.w3.org/2005/Atom}title")
        )
        link = ""
        for link_el in (
            entry.findall("atom:link", atom_ns)
            + entry.findall("{http://www.w3.org/2005/Atom}link")
        ):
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
            entries.append({
                "title": title or f"{source_name} watch story",
                "url": link,
                "summary": summary[:2000],
                "source": source_name,
            })

    return entries


def fetch_candidates():
    candidates, seen = [], set()
    per_source_counts = {}

    for source_name, feed_url in WATCH_RSS_FEEDS:
        if per_source_counts.get(source_name, 0) >= 18:
            continue
        try:
            response = SESSION.get(
                feed_url,
                headers={"Referer": f"https://{urlparse(feed_url).netloc}/"},
                timeout=18,
            )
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
            response = SESSION.get(
                page_url,
                headers={"Referer": page_url},
                timeout=20,
            )
            response.raise_for_status()

            parser = ArticleParser(response.url)
            parser.feed(response.text)

            for link in parser.links[:35]:
                if link not in seen:
                    seen.add(link)
                    candidates.append({
                        "title": f"{source_name} watch article",
                        "url": link,
                        "summary": "",
                        "source": source_name,
                    })
                    per_source_counts[source_name] = per_source_counts.get(source_name, 0) + 1
                    if per_source_counts[source_name] >= 18:
                        break

        except Exception as exc:
            log.warning("Discovery error (%s): %s", page_url, exc)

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

    buckets = {}
    bucket_order = []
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
        response = SESSION.get(
            url,
            headers={"Referer": f"https://{urlparse(url).netloc}/"},
            timeout=25,
        )
        response.raise_for_status()

        parser = ArticleParser(response.url)
        parser.feed(response.text)

        body = clean_article_text(
            "\n\n".join(parser.paragraphs)
        )

        if len(body) < 200:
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
            "source": source_name,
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
            "source": source_name,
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
    "Hamilton", "Bulova", "Timex", "Doxa", "Anoma",
)


def _find_brands(text):
    found = []
    for brand in WATCH_BRANDS:
        if re.search(
            r"\b" + re.escape(brand) + r"\b",
            text,
            re.I,
        ):
            found.append(brand)
    return found


def deterministic_research(article):
    """Extract conservative facts without inventing watch specifications."""
    text = clean_article_text(article.get("text", ""))
    title = clean_text(article.get("title", ""))

    title_brands = _find_brands(title)
    lead_text = "\n".join(text.splitlines()[:4])
    lead_brands = _find_brands(lead_text)
    all_brands = _find_brands(f"{title}\n{text}")

    found_brands = list(dict.fromkeys(title_brands + lead_brands + all_brands))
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
        "chronograph", "flyback", "perpetual", "tourbillon",
        "rolex", "patek", "omega", "cartier",
        "tudor", "seiko", "vacheron", "audemars",
        "christie's", "sotheby's", "phillips",
        "estimate", "sold", "hammer price",
    )

    for sentence in sentences:
        lower = sentence.lower()

        if is_boilerplate_or_ad_text(sentence):
            continue

        if any(term in lower for term in relevance_terms):
            relevant_sentences.append(sentence)

    if not relevant_sentences:
        relevant_sentences = [
            sentence
            for sentence in sentences
            if not is_boilerplate_or_ad_text(sentence)
        ]

    summary = " ".join(relevant_sentences[:8])[:1500]

    search_terms = []
    if primary_brand:
        search_terms.append(primary_brand)
    if title:
        search_terms.append(title)
    for brand in found_brands[1:3]:
        search_terms.append(brand)
    if not search_terms:
        search_terms.append("watch article")

    return {
        "article_summary": summary or title,
        "primary_subject": title,
        "brand": primary_brand,
        "model": "",
        "reference": "",
        "dial": "",
        "watch_visual_description": (
            f"{primary_brand} watch from {title}"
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

    if not _gemini_available() and not (FALLBACK_API_KEY and FALLBACK_BASE_URL):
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

ARTICLE SOURCE:
{article.get('source', '')}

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
        timeout=30,
    )

    if not research:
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

    for key in (
        "brand", "article_summary",
        "watch_visual_description",
    ):
        if not clean_text(research.get(key)):
            research[key] = fallback[key]

    return research


# ============================================================
# SCRIPT GENERATION (STANDARD / HUMAN / MEME)
# ============================================================

def _human_fallback_script(article, research):
    base = fallback_script(article, research)
    brand = clean_text(research.get("brand", ""))
    model = clean_text(research.get("model", ""))
    subject = " ".join(x for x in (brand, model) if x) or clean_text(article.get("title", "this watch"))

    reactions = [
        limit_scene(f"Okay, look at {subject} for a second.", max_words=11),
        limit_scene(f"Honestly, {base['scenes'][1]['voice']}", max_words=19),
        limit_scene(f"Wait—{base['scenes'][2]['voice']}", max_words=19),
        limit_scene(f"Here is the catch: {base['scenes'][3]['voice']}", max_words=19),
        limit_scene(f"So is {subject} actually worth it? {base['scenes'][4]['voice']}", max_words=19),
    ]
    for idx, scene in enumerate(base["scenes"]):
        scene["voice"] = sanitize_human_words(reactions[idx])
    base["caption"] = f"{base['title']} — honest take ({article.get('source', 'The Chrono Archive')})"[:2200]
    return base


def _meme_fallback_script(article, research):
    base = fallback_script(article, research)
    brand = clean_text(research.get("brand", ""))
    model = clean_text(research.get("model", ""))
    subject = " ".join(x for x in (brand, model) if x) or clean_text(article.get("title", "this watch"))

    meme_lines = [
        limit_scene(f"Yo what kind of {subject} is this?!", max_words=11),
        limit_scene(f"Bro why is nobody talking about {base['scenes'][1]['voice']}", max_words=19),
        limit_scene(f"Nah hold on, {base['scenes'][2]['voice']}", max_words=19),
        limit_scene(f"Ayo what kind of bomboclat move is {base['scenes'][3]['voice']}", max_words=19),
        limit_scene(f"Chat is {subject} cooked or valid? {base['scenes'][4]['voice']}", max_words=19),
    ]
    for idx, scene in enumerate(base["scenes"]):
        scene["voice"] = prep_spoken_text(meme_lines[idx])
    base["caption"] = f"{base['title']} — unhinged watch check ({article.get('source', 'The Chrono Archive')})"[:2200]
    return base


def generate_script(article, research, topic_query="", voice_style="standard"):
    style = (voice_style or VOICE_STYLE or "standard").strip().lower()

    if not _gemini_available() and not (FALLBACK_API_KEY and FALLBACK_BASE_URL):
        if style == "meme":
            return _meme_fallback_script(article, research)
        if style == "human":
            return _human_fallback_script(article, research)
        return fallback_script(article, research)

    focus = (
        f"Additional user topic: {topic_query}\n"
        if topic_query else ""
    )

    if style == "meme":
        style_instructions = """
VOICE STYLE: UNHINGED MEME / BRAINROT COLLECTOR AUDIO
- Write chaotic, funny, internet-brained watch reaction lines inspired by viral clip energy like "what kind of fruit is this" or "what kind of bomboclat is this".
- Keep it punchy, absurd, and expressive for short-form Reels while still referencing real details from the article.
- Do NOT invent fake specs or reference numbers; keep watch facts grounded in the article.
- Scene 1 hook: maximum 11 words.
- Scenes 2-5: 10-18 words each.
"""
    elif style == "human":
        style_instructions = """
VOICE STYLE: HUMAN WATCH COLLECTOR & EDITOR
- Sound like a sharp, opinionated watch friend talking out loud—not a spec sheet or robotic AI.
- BANNED WORDS: Never use "timepiece", "horological", "masterpiece", "delve", "testament", "elevate", "stunning", "boasts", "unveils", or "craftsmanship".
- Mix short 3-6 word reactions ("Honestly, that's bold.", "Wait a second.") with natural conversational sentences.
- Strictly grounded in the article; never invent facts or specifications.
- Scene 1 hook: maximum 11 words.
- Scenes 2-5: 13-19 words each.
"""
    else:
        style_instructions = """
VOICE STYLE: FACTUAL HOROLOGY REEL
- Short, natural spoken sentences.
- Strictly grounded in the article; never invent facts or specifications.
- Scene 1 hook: maximum 11 words.
- Scenes 2-5: 14-19 words each.
"""

    prompt = f"""
Write a factual, grounded horology Reel script.

{focus}{style_instructions}

RULES:
- Exactly 5 scenes.
- Do not include advertisements or unrelated marketing copy.
- photo_hint describes a literal image for that scene.
- image_search must include exact brand/model/reference when relevant.
- Match the visual to the narration.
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
        temperature=0.75 if style == "meme" else (0.55 if style == "human" else 0.35),
        timeout=30,
    )

    if (
        not data
        or not isinstance(data.get("scenes"), list)
        or len(data["scenes"]) != 5
    ):
        if style == "meme":
            return _meme_fallback_script(article, research)
        if style == "human":
            return _human_fallback_script(article, research)
        return fallback_script(article, research)

    valid_views = {
        "front", "back", "detail", "wrist", "people",
        "workshop", "historical", "environment",
    }

    for idx, scene in enumerate(data["scenes"]):
        max_w = 11 if idx == 0 else 20
        raw_voice = prep_spoken_text(scene.get("voice", ""))
        if style == "human":
            raw_voice = sanitize_human_words(raw_voice)

        scene["voice"] = limit_scene(
            raw_voice,
            max_words=max_w,
        )

        if is_boilerplate_or_ad_text(scene["voice"]):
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
            if style == "meme":
                return _meme_fallback_script(article, research)
            if style == "human":
                return _human_fallback_script(article, research)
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
        or build_caption(data["title"], article.get("source", ""))
    )[:2200]

    return data


def fallback_script(article, research=None):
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
        and not is_boilerplate_or_ad_text(sentence)
    ]

    relevance_terms = (
        "watch", "watches", "timepiece", "auction",
        "lot", "reference", "dial", "movement",
        "case", "chronograph", "flyback", "caliber", "calibre",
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

    brand = clean_text(research.get("brand", ""))
    model = clean_text(research.get("model", ""))
    reference = clean_text(research.get("reference", ""))

    identity = " ".join(
        item for item in (brand, model, reference)
        if item
    )

    hook = limit_scene(
        title if title.endswith((".", "!", "?")) else f"{title}.",
        max_words=11,
    )

    body_pool = []
    for sentence in sentences:
        cleaned = limit_scene(sentence, max_words=19)
        if cleaned and cleaned not in body_pool and cleaned != hook:
            body_pool.append(cleaned)
        if len(body_pool) == 4:
            break

    while len(body_pool) < 4:
        if len(body_pool) == 0:
            body_pool.append(
                limit_scene(f"This story covers {title}.", max_words=19)
            )
        elif identity and len(body_pool) == 1:
            body_pool.append(
                limit_scene(f"The focus is on {identity}.", max_words=19)
            )
        else:
            body_pool.append(
                "Details come directly from the published article."
            )

    selected = [hook] + body_pool[:4]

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
        "watch editorial photograph",
    ]

    scenes = []

    for index in range(5):
        scene = {
            "voice": selected[index],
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
        "caption": build_caption(title, article.get("source", "")),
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

    return unique[:10]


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

    return candidates[:MAX_IMAGES_PER_SCENE]


# ============================================================
# IMAGE FILTERING + VISION JUDGE
# ============================================================

def _matches_target_identity(item, research):
    blob = f"{clean_text(item.get('meta', '')).lower()} {str(item.get('url', '')).lower()}"
    brand = clean_text(research.get("brand", "")).lower()
    model = clean_text(research.get("model", "")).lower()
    reference = clean_text(research.get("reference", "")).lower()

    known_brands = (
        "rolex", "cartier", "omega", "tudor",
        "seiko", "grand seiko", "longines", "citizen", "casio", "fossil",
        "tag heuer", "heuer", "patek philippe",
        "audemars piguet", "vacheron constantin",
        "iwc", "breitling", "anoma",
        "alpina", "frederique constant", "atelier wen",
        "hanhart", "nomos", "oris", "sinn", "tissot",
        "blancpain", "breguet", "zenith", "panerai",
        "richard mille", "jaeger-lecoultre", "piaget",
    )
    if brand:
        for other_brand in known_brands:
            if other_brand in blob and other_brand not in brand and brand not in other_brand:
                return False

    if reference and reference in blob:
        return True
    if model and len(model) >= 3:
        model_tokens = [w for w in re.findall(r"[a-z0-9]{3,}", model) if w not in {"the", "with", "edition", "watch"}]
        if model in blob or (model_tokens and sum(1 for t in model_tokens if t in blob) >= min(2, len(model_tokens))):
            return True
        if brand and brand in blob and not model_tokens:
            return True
        return False
    if brand and brand in blob:
        return True
    return not (brand or model or reference)


def metadata_score(item, article, research, scene):
    meta = clean_text(
        item.get("meta", "")
    ).lower()

    url = item.get("url", "").lower()
    blob = f"{meta} {url}"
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

    if item.get("search_query") == "article image":
        score += 45

    if reference and reference in blob:
        score += 100

    if brand and brand in blob:
        score += 45

    if model and model in blob:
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
    ) or is_watch_tool_text(blob):
        score -= 150

    known_brands = (
        "rolex", "cartier", "omega", "tudor",
        "seiko", "grand seiko", "longines", "citizen", "casio", "fossil",
        "tag heuer", "heuer", "patek philippe",
        "audemars piguet", "vacheron constantin",
        "iwc", "breitling", "anoma",
        "alpina", "frederique constant", "atelier wen",
        "hanhart", "nomos", "oris", "sinn", "tissot",
        "blancpain", "breguet", "zenith", "panerai",
        "richard mille", "jaeger-lecoultre", "piaget",
    )

    for other_brand in known_brands:
        if (
            other_brand in blob
            and brand
            and other_brand not in brand
            and brand not in other_brand
        ):
            score -= 120

    if brand and brand not in blob:
        score -= 50

    return score


def is_usable_photo(image):
    width, height = image.size

    if width < 420 or height < 300:
        return False

    if width > height * 2.2 and height < 520:
        return False

    return True


def is_mostly_white_cutout(image):
    small = image.resize(
        (64, 64),
        Image.Resampling.BILINEAR,
    )

    data_fn = getattr(small, "get_flattened_data", small.getdata)
    pixels = list(data_fn())

    bright = sum(
        1
        for r, g, b in pixels
        if r > 242 and g > 242 and b > 242
    )

    return bright / max(1, len(pixels)) > 0.52


def load_image_bytes(raw):
    if not raw or len(raw) < 1024:
        raise ValueError("Image byte payload too small or empty")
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
            centering=(0.5, 0.38),
        )

    else:
        bg = ImageOps.fit(
            source,
            (WIDTH, HEIGHT),
            method=Image.Resampling.LANCZOS,
        )

        bg = bg.filter(
            ImageFilter.GaussianBlur(36)
        )

        bg = Image.blend(
            bg,
            Image.new(
                "RGB",
                (WIDTH, HEIGHT),
                (8, 10, 14),
            ),
            0.66,
        )

        foreground_height = int(
            min(1520, max(1040, WIDTH / aspect))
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
        fade = 65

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
                (HEIGHT - foreground_height) // 2 - 110,
                HEIGHT - foreground_height - 410,
            ),
        )

        canvas.paste(
            foreground,
            (0, y),
            mask,
        )

    gradient_height = 780

    gradient = Image.new(
        "L",
        (WIDTH, gradient_height),
    )

    gradient_draw = ImageDraw.Draw(gradient)

    for y in range(gradient_height):
        gradient_draw.line(
            [(0, y), (WIDTH, y)],
            fill=int(
                195 * (y / gradient_height) ** 1.65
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

    top_height = 310

    top_gradient = Image.new(
        "L",
        (WIDTH, top_height),
    )

    top_draw = ImageDraw.Draw(top_gradient)

    for y in range(top_height):
        top_draw.line(
            [(0, y), (WIDTH, y)],
            fill=int(
                135 * (1 - y / top_height) ** 1.5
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

    canvas = ImageOps.autocontrast(canvas, cutoff=0.3)
    canvas.save(output, "JPEG", quality=95)


def judge_image_with_gemini(
    image_path,
    article,
    research,
    scene,
):
    if not _gemini_available() and not (FALLBACK_API_KEY and FALLBACK_BASE_URL):
        return None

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
- Image shows a magnifying glass, loupe, magnifier, or watchmaker tools: maximum 10.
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
            timeout=30,
            images=[image],
        )

        if not verdict:
            return None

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

        if is_watch_tool_text(verdict.get("reason", "")):
            score = min(score, 10)

        verdict["score"] = score

        log.info(
            "VISION SCORE: %d | %s",
            score,
            verdict.get("reason", ""),
        )

        return verdict

    except Exception as exc:
        log.warning("Vision judge error: %s", exc)
        return None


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
    best_identity_unverified = None
    best_identity_unverified_score = -1
    vision_was_used = False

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
                continue
            if url in used_urls:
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

            raw = response.content
            source_image = load_image_bytes(raw)

            if not is_usable_photo(source_image):
                continue

            meta_pts = metadata_score(
                item, article, research, scene
            )
            if url in used_urls:
                meta_pts -= 25

            if _matches_target_identity(item, research) and meta_pts > best_identity_unverified_score:
                best_identity_unverified_score = meta_pts
                best_identity_unverified = (url, raw, item.get("search_query", ""))

            if _gemini_available() or (FALLBACK_API_KEY and FALLBACK_BASE_URL):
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

                if verdict is not None:
                    vision_was_used = True
                    score = int(verdict.get("score", 0))
                    reason = verdict.get("reason", "")

                    verified_cache[url] = {
                        "score": score,
                        "reason": reason,
                    }

                    adj_score = score - (8 if url in used_urls else 0)
                    if adj_score > best_score:
                        best_score = adj_score
                        best = (url, raw)
                        best_reason = reason

                    if best_score >= 92:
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

    if best_identity_unverified and (not vision_was_used or best_identity_unverified_score >= 75):
        url, raw, origin = best_identity_unverified
        compose_photo(
            load_image_bytes(raw),
            output,
            variant=seed % 5,
        )
        used_urls.add(url)
        log.warning(
            "Using identity-matched candidate (%s, meta_score=%d) for scene %d: %s",
            origin,
            best_identity_unverified_score,
            seed,
            url[:140],
        )
        return url

    def _is_irrelevant_fallback_img(u, m):
        blob_f = f"{str(u or '').lower()} {clean_text(m or '').lower()}"
        if is_watch_tool_text(blob_f) or any(term in blob_f for term in BAD_IMAGE_TERMS):
            return True
        if re.search(r"\bslide[_-]?\d+\b", blob_f):
            return True
        b_low = clean_text(research.get("brand", "")).lower()
        m_low = clean_text(research.get("model", "")).lower()
        r_low = clean_text(research.get("reference", "")).lower()
        if (b_low or m_low or r_low) and not _matches_target_identity({"url": u, "meta": m}, research):
            return True
        return False

    # 1. Try any unused article image matching the target watch identity
    for art_img in (article.get("images") or []):
        art_url = art_img.get("url", "")
        art_meta = art_img.get("meta", "")
        if not art_url or not is_photo_url(art_url) or art_url in used_urls:
            continue
        if _is_irrelevant_fallback_img(art_url, art_meta):
            continue
        cached_art = verified_cache.get(art_url)
        if cached_art and cached_art.get("score", 0) < 45:
            continue
        try:
            r = SESSION.get(art_url, timeout=15)
            if r.ok and len(r.content) >= 12000:
                im = load_image_bytes(r.content)
                if is_usable_photo(im):
                    compose_photo(im, output, variant=seed % 5)
                    used_urls.add(art_url)
                    log.warning("Recovered unused article image for scene %d: %s", seed, art_url[:140])
                    return art_url
        except Exception:
            continue

    # 2. Try any other unused candidate URL matching the target watch identity
    for item in candidates:
        cand_url = item.get("url", "")
        cand_meta = item.get("meta", "")
        if not cand_url or not is_photo_url(cand_url) or cand_url in used_urls:
            continue
        if _is_irrelevant_fallback_img(cand_url, cand_meta):
            continue
        cached_info = verified_cache.get(cand_url)
        if cached_info and cached_info.get("score", 0) < 45:
            continue
        try:
            r = SESSION.get(cand_url, timeout=15)
            if r.ok and len(r.content) >= 12000:
                im = load_image_bytes(r.content)
                if is_usable_photo(im):
                    compose_photo(im, output, variant=seed % 5)
                    used_urls.add(cand_url)
                    log.warning("Using unused candidate image for scene %d: %s", seed, cand_url[:140])
                    return cand_url
        except Exception:
            continue

    # 3. Only reuse a verified image if NO unused images remain, preferring unused verified ones first
    unused_verified = [
        (u, info)
        for u, info in verified_cache.items()
        if info.get("score", 0) >= VISION_MIN_SCORE and u not in used_urls
    ]
    fallback_verified = [
        (u, info)
        for u, info in verified_cache.items()
        if info.get("score", 0) >= VISION_MIN_SCORE
    ]
    reuse_pool = unused_verified or fallback_verified
    if reuse_pool:
        reuse_pool.sort(key=lambda pair: pair[1].get("score", 0), reverse=True)
        reuse_url, reuse_info = reuse_pool[0]
        try:
            resp = SESSION.get(reuse_url, timeout=20)
            if resp.ok and len(resp.content) >= 12000:
                compose_photo(
                    load_image_bytes(resp.content),
                    output,
                    variant=(seed + len(used_urls)) % 5,
                )
                used_urls.add(reuse_url)
                log.warning(
                    "Reusing verified scene image (score=%d) for scene %d (no unused images left)",
                    reuse_info.get("score", 0),
                    seed,
                )
                return reuse_url
        except Exception:
            pass

    make_backdrop(output, seed)
    return ""


# ============================================================
# TTS & WORD-ALIGNED TIMING
# ============================================================

def _parse_vtt_or_srt_cues(subtitle_path):
    if not subtitle_path or not Path(subtitle_path).exists():
        return []

    raw = Path(subtitle_path).read_text(encoding="utf-8", errors="ignore")
    if not raw.strip():
        return []

    def parse_ts(ts_str):
        ts_str = ts_str.strip().replace(",", ".")
        parts = ts_str.split(":")
        if len(parts) == 3:
            h, m, s = parts
            return int(h) * 3600 + int(m) * 60 + float(s)
        if len(parts) == 2:
            m, s = parts
            return int(m) * 60 + float(s)
        return 0.0

    cues = []
    blocks = re.split(r"\r?\n\s*\r?\n", raw.strip())
    time_line_re = re.compile(
        r"(\d{1,2}:\d{2}(?::\d{2})?[.,]\d{1,3})\s*-->\s*(\d{1,2}:\d{2}(?::\d{2})?[.,]\d{1,3})"
    )

    for block in blocks:
        lines = [line.strip() for line in block.splitlines() if line.strip()]
        if not lines:
            continue
        ts_match = None
        ts_idx = -1
        for idx, line in enumerate(lines):
            m = time_line_re.search(line)
            if m:
                ts_match = m
                ts_idx = idx
                break
        if not ts_match:
            continue
        start_s = parse_ts(ts_match.group(1))
        end_s = parse_ts(ts_match.group(2))
        cue_text = " ".join(lines[ts_idx + 1 :])
        cue_text = clean_text(re.sub(r"<[^>]+>", "", cue_text))
        if cue_text and end_s > start_s:
            cues.append((start_s, end_s, cue_text))

    return cues


def _apply_meme_audio_flavour(mp3_path):
    raw_mp3 = mp3_path.with_name(f"raw_{mp3_path.name}")
    try:
        mp3_path.replace(raw_mp3)
        # Slightly higher-pitched + faster unhinged meme delivery without breaking speech clarity
        run([
            "ffmpeg",
            "-y",
            "-i",
            str(raw_mp3),
            "-af",
            "asetrate=44100*1.12,aresample=44100,atempo=1.06",
            "-c:a",
            "libmp3lame",
            "-b:a",
            "128k",
            str(mp3_path),
        ], timeout=60)
        raw_mp3.unlink(missing_ok=True)
    except Exception as exc:
        log.warning("Meme audio effect skipped: %s", exc)
        if raw_mp3.exists() and not mp3_path.exists():
            raw_mp3.replace(mp3_path)
        else:
            raw_mp3.unlink(missing_ok=True)


def tts_mp3(text, output, timings_out=None, voice_style="standard"):
    spoken = prep_spoken_text(text)
    output.unlink(missing_ok=True)
    sub_file = output.with_suffix(".vtt")
    sub_file.unlink(missing_ok=True)

    style = (voice_style or VOICE_STYLE or "standard").strip().lower()
    raw_rate = "+16%" if style == "meme" else TTS_RATE
    raw_pitch = "+5Hz" if style == "meme" else TTS_PITCH

    def _norm_edge_rate(val):
        s = str(val or "").strip()
        if not s or s.lower() in {"0", "0%", "+0%", "-0%"}:
            return ""
        if not s.endswith("%"):
            s = f"{s}%"
        if s[0] not in "+-":
            s = f"+{s}"
        return s

    def _norm_edge_pitch(val):
        s = str(val or "").strip()
        if not s or s.lower() in {"0", "0hz", "+0hz", "-0hz"}:
            return ""
        if not s.lower().endswith("hz"):
            s = f"{s}Hz"
        if s[0] not in "+-":
            s = f"+{s}"
        return s

    rate_val = _norm_edge_rate(raw_rate)
    pitch_val = _norm_edge_pitch(raw_pitch)

    voices = []
    if style == "meme":
        for v in ("en-US-GuyNeural", "en-US-ChristopherNeural", TTS_VOICE):
            if v and v not in voices:
                voices.append(v)
    for voice in EDGE_VOICES:
        if voice and voice not in voices:
            voices.append(voice)

    for v_idx, voice in enumerate(voices):
        for attempt in range(2):
            try:
                use_rate = rate_val if attempt == 0 else ""
                use_pitch = pitch_val if attempt == 0 else ""
                command = [
                    "edge-tts",
                    "--voice",
                    voice,
                    "--text",
                    spoken,
                    "--write-media",
                    str(output),
                    "--write-subtitles",
                    str(sub_file),
                ]

                if use_rate:
                    command.append(
                        f"--rate={use_rate}"
                    )

                if use_pitch:
                    command.append(
                        f"--pitch={use_pitch}"
                    )

                run(command, timeout=90)

                if (
                    output.exists()
                    and output.stat().st_size > 1000
                ):
                    cues = _parse_vtt_or_srt_cues(sub_file) if timings_out is not None else []
                    sub_file.unlink(missing_ok=True)
                    if style == "meme":
                        before_dur = audio_duration(output)
                        _apply_meme_audio_flavour(output)
                        after_dur = audio_duration(output)
                        factor = (after_dur / before_dur) if before_dur > 0 else 1.0
                        if timings_out is not None:
                            timings_out.clear()
                            timings_out.extend([
                                (s * factor, e * factor, t)
                                for s, e, t in cues
                            ])
                    elif timings_out is not None:
                        timings_out.clear()
                        timings_out.extend(cues)
                    return

            except Exception as exc:
                err_str = str(exc)
                log.warning(
                    "TTS %s attempt %d: %s",
                    voice,
                    attempt + 1,
                    err_str[:240],
                )
                sub_file.unlink(missing_ok=True)
                time.sleep(1.5 + attempt)
                if "1006" in err_str or "ConnectionClosedBeforeAudio" in err_str or "NoAudioReceived" in err_str:
                    break

    sub_file.unlink(missing_ok=True)
    if timings_out is not None:
        timings_out.clear()

    # Secondary TTS fallback via gTTS (if installed and reachable) before falling back to silent audio
    try:
        from gtts import gTTS
        tts_obj = gTTS(text=spoken or "Watch story.", lang="en", slow=False)
        tts_obj.save(str(output))
        if output.exists() and output.stat().st_size > 1000:
            log.info("TTS succeeded via gTTS fallback.")
            return
    except Exception as exc:
        log.warning("gTTS fallback unavailable/failed: %s", exc)

    log.error("All TTS providers failed for text: %r — generating silent audio track (no hum).", spoken[:80])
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
# SUBTITLES (STRICT SAFE-AREA + VOICE-OVER ALIGNED)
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


def _wrap_chunk_to_safe_box(chunk, font, max_width_px):
    words = [w for w in str(chunk or "").split() if w]
    if not words:
        return []

    def measure(w_list):
        line = " ".join(w_list)
        bbox = font.getbbox(line)
        return bbox[2] - bbox[0]

    lines = []
    current = []

    for word in words:
        test = current + [word]
        if not current or measure(test) <= max_width_px:
            current = test
        else:
            lines.append(" ".join(current))
            current = [word]

    if current:
        lines.append(" ".join(current))

    return lines


def caption_chunks(text, max_words=3, font=None, max_width_px=820):
    words = [w for w in str(text or "").split() if w]
    if not words:
        return [text]

    font = font or load_font(64, bold=True)
    raw_chunks = []
    current = []

    for word in words:
        current.append(word)
        wrapped = _wrap_chunk_to_safe_box(" ".join(current), font, max_width_px)
        if (
            len(wrapped) > 2
            or len(current) >= max_words
            or re.search(r"[.,!?;:]$", word)
        ):
            if len(wrapped) > 2 and len(current) > 1:
                current.pop()
                raw_chunks.append(" ".join(current))
                current = [word]
            else:
                raw_chunks.append(" ".join(current))
                current = []

    if current:
        raw_chunks.append(" ".join(current))

    final_chunks = []
    for chunk in raw_chunks:
        lines = _wrap_chunk_to_safe_box(chunk, font, max_width_px)
        if not lines:
            continue
        if len(lines) > 2:
            for i in range(0, len(lines), 2):
                final_chunks.append("\\N".join(lines[i : i + 2]))
        else:
            final_chunks.append("\\N".join(lines))

    return final_chunks or [text]


def _align_chunks_to_voiceover(chunks, duration, cues=None):
    total_dur = max(0.2, float(duration))
    n = len(chunks)
    if n == 0:
        return []

    timed_words = []
    if cues:
        for cue_start, cue_end, cue_text in cues:
            c_words = [w for w in cue_text.split() if w]
            if not c_words:
                continue
            span = max(0.04, cue_end - cue_start)
            step = span / len(c_words)
            for idx, w in enumerate(c_words):
                w_start = max(0.0, min(total_dur - 0.03, cue_start + idx * step))
                w_end = max(w_start + 0.03, min(total_dur, cue_start + (idx + 1) * step))
                timed_words.append((w_start, w_end, w))

    if timed_words:
        intervals = []
        word_cursor = 0
        total_t_words = len(timed_words)

        for i, chunk in enumerate(chunks):
            plain_chunk = chunk.replace("\\N", " ")
            chunk_word_count = max(1, len(plain_chunk.split()))

            if i == 0:
                start_t = min(timed_words[0][0], total_dur * 0.05)
            else:
                prev_end = intervals[-1][1]
                if word_cursor < total_t_words:
                    start_t = max(prev_end, timed_words[word_cursor][0])
                else:
                    start_t = prev_end

            end_cursor = min(total_t_words, word_cursor + chunk_word_count)
            if i == n - 1:
                end_t = total_dur
            elif end_cursor > word_cursor:
                end_t = max(start_t + 0.12, timed_words[end_cursor - 1][1])
            else:
                end_t = min(total_dur, start_t + total_dur / n)

            word_cursor = end_cursor
            intervals.append((start_t, min(total_dur, end_t)))

        cleaned = []
        prev_e = 0.0
        for idx, (s, e) in enumerate(intervals):
            s = max(prev_e, min(s, total_dur - 0.05))
            if idx == n - 1:
                e = total_dur
            else:
                e = max(s + 0.10, min(e, total_dur))
            cleaned.append((s, e))
            prev_e = e
        return cleaned

    weights = []
    for chunk in chunks:
        plain = re.sub(r"[^A-Za-z0-9]+", "", chunk.replace("\\N", " "))
        weights.append(max(1.0, float(len(plain))))
    weight_sum = sum(weights)

    intervals = []
    cursor = 0.0
    for idx, w in enumerate(weights):
        s = cursor
        if idx == n - 1:
            e = total_dur
        else:
            e = min(total_dur, s + total_dur * (w / weight_sum))
        intervals.append((s, max(s + 0.08, e)))
        cursor = e
    return intervals


def write_ass(text, duration, output, cues=None):
    safe_margin_lr = 90
    max_text_width_px = WIDTH - (safe_margin_lr * 2) - 40
    font_size = 64
    caption_font = load_font(font_size, bold=True)

    chunks = caption_chunks(
        text,
        max_words=3,
        font=caption_font,
        max_width_px=max_text_width_px,
    )

    intervals = _align_chunks_to_voiceover(
        chunks,
        duration,
        cues=cues,
    )

    events = []

    for chunk, (start, end) in zip(chunks, intervals):
        if end - start < 0.04:
            continue

        safe = (
            chunk.replace("\\", "\\\\")
            .replace("\\\\N", "\\N")
            .replace("{", "\\{")
            .replace("}", "\\}")
        )

        fade_ms = min(35, max(10, int((end - start) * 1000 * 0.2)))

        events.append(
            f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Caption,,"
            f"0,0,0,,{{\\fad({fade_ms},{fade_ms})\\fscx95\\fscy95"
            f"\\t(0,80,\\fscx100\\fscy100)}}{safe}"
        )

    events.append(
        f"Dialogue: 0,{ass_time(0)},{ass_time(duration)},Brand,,"
        "0,0,0,,THE CHRONO ARCHIVE"
    )

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {WIDTH}\n"
        f"PlayResY: {HEIGHT}\n"
        "WrapStyle: 2\n"
        "\n[V4+ Styles]\n"
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,"
        "OutlineColour,BackColour,Bold,Italic,Underline,StrikeOut,ScaleX,"
        "ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,"
        "MarginL,MarginR,MarginV,Encoding\n"
        f"Style: Caption,DejaVu Sans,{font_size},&H00FFFFFF,&H0000FFFF,&H000B0D12,"
        f"&HAA000000,1,0,0,0,100,100,0,0,1,5,2,2,{safe_margin_lr},{safe_margin_lr},390,1\n"
        "Style: Brand,DejaVu Serif,32,&H005AA1C8,&H0000FFFF,&H00101010,"
        "&H00000000,1,0,0,0,100,100,8,0,1,3,0,8,80,80,150,1\n"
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

    inputs = [
        "-loop",
        "1",
        "-i",
        str(jpg_path),
        "-i",
        str(mp3_path),
    ]

    # Keep per-scene clip audio pure voiceover so background music plays continuously across cuts
    audio_filter = (
        "[1:a]aformat=sample_fmts=fltp:sample_rates=44100:"
        "channel_layouts=stereo,volume=1.08[aout]"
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


def _apply_continuous_music(video_in, total_dur, output, music_track=None):
    gain = max(0.02, min(0.65, MUSIC_GAIN))
    fade_out_st = max(0.0, total_dur - 1.2)
    if music_track:
        filter_complex = (
            f"[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"volume=1.05[voice];"
            f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"atrim=0:{total_dur:.3f},asetpts=PTS-STARTPTS,volume={gain:.3f},"
            f"afade=t=in:st=0:d=1.0,afade=t=out:st={fade_out_st:.3f}:d=1.2[music];"
            f"[voice][music]amix=inputs=2:duration=first:normalize=0,{LOUDNORM}[aout]"
        )
        run([
            "ffmpeg",
            "-y",
            "-i",
            str(video_in),
            "-stream_loop",
            "-1",
            "-i",
            str(music_track),
            "-filter_complex",
            filter_complex,
            "-map",
            "0:v",
            "-map",
            "[aout]",
            "-t",
            f"{total_dur:.3f}",
            "-c:v",
            "copy",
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
    else:
        chord = (
            "0.015*sin(2*PI*110*t)+"
            "0.010*sin(2*PI*164.81*t)+"
            "0.007*sin(2*PI*246.94*t)"
        )
        quiet_gain = min(0.03, gain * 0.14)
        filter_complex = (
            f"[0:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,"
            f"volume=1.08[voice];"
            f"aevalsrc='{chord}':s=44100:c=stereo:d={total_dur:.3f},"
            f"lowpass=f=320,volume={quiet_gain:.4f},"
            f"afade=t=in:st=0:d=1.0,afade=t=out:st={fade_out_st:.3f}:d=1.2[music];"
            f"[voice][music]amix=inputs=2:duration=first:normalize=0,{LOUDNORM}[aout]"
        )
        run([
            "ffmpeg",
            "-y",
            "-i",
            str(video_in),
            "-filter_complex",
            filter_complex,
            "-map",
            "0:v",
            "-map",
            "[aout]",
            "-t",
            f"{total_dur:.3f}",
            "-c:v",
            "copy",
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


def concat_clips_with_xfade(
    clips,
    durations,
    output,
    music_track=None,
):
    if not clips:
        raise RuntimeError(
            "No scene clips to concatenate."
        )

    if len(clips) == 1:
        _apply_continuous_music(
            clips[0],
            max(2.0, float(durations[0] if durations else 6.0)),
            output,
            music_track=music_track,
        )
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
        f"{previous_audio}aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo[vout_a]"
    )

    raw_concat = output.with_name(f"raw_concat_{output.name}")
    run([
        "ffmpeg",
        "-y",
        *inputs,
        "-filter_complex",
        ";".join(parts),
        "-map",
        previous_video,
        "-map",
        "[vout_a]",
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
        str(raw_concat),
    ], timeout=360)

    total_reel_dur = max(2.0, float(elapsed))
    _apply_continuous_music(raw_concat, total_reel_dur, output, music_track=music_track)
    raw_concat.unlink(missing_ok=True)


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

    if not publish.ok:
        log.error(
            "Instagram media_publish failed (%s): %s",
            publish.status_code,
            publish.text,
        )
        try:
            err_obj = publish.json().get("error") or {}
            if int(err_obj.get("error_subcode") or 0) == 2207042:
                log.warning(
                    "Instagram rolling 24h Content Publishing API limit reached (2207042). "
                    "Skipping publish cleanly without failing the build."
                )
                return
        except Exception:
            pass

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
    recent_subjects = load_recent_subjects()
    recent_sources = load_recent_sources()
    last_source = recent_sources[-1].lower() if recent_sources else ""
    query = clean_text(topic_query).lower()

    if query.startswith(("http://", "https://")):
        return {
            "title": "Selected article",
            "url": query,
            "summary": "",
            "source": _infer_source_name(query),
        }

    def score(candidate):
        title = clean_text(candidate.get("title", "")).lower()
        summary = clean_text(candidate.get("summary", "")).lower()
        url = str(candidate.get("url", "")).lower()
        source_name = clean_text(
            candidate.get("source") or _infer_source_name(url)
        ).lower()
        blob = f"{title} {summary} {url} {source_name}"

        value = 0

        if last_source and source_name == last_source:
            value -= 70
        elif source_name and source_name not in {s.lower() for s in recent_sources[-3:]}:
            value += 40

        if is_watch_tool_text(blob) and not (query and any(t in blob for t in re.findall(r"[a-z0-9]{2,}", query))):
            value -= 2500

        if is_blocked_niche_text(blob):
            if query and query in blob:
                value += 20
            else:
                value -= 2500

        if query and query in blob:
            value += 140

        for term in re.findall(r"[a-z0-9]{2,}", query):
            if term in blob:
                value += 18

        if candidate.get("url") in picked_urls:
            value -= 10000

        if candidate.get("url") in used:
            value -= 180

        for prev_subj in recent_subjects[-25:]:
            tokens = [
                w for w in re.findall(r"[a-z0-9]{3,}", prev_subj)
                if w not in {"watch", "watches", "the", "and", "with", "for", "from"}
            ]
            if prev_subj and prev_subj in blob:
                value -= 220
            elif tokens and sum(1 for t in tokens if t in title) >= min(2, len(tokens)):
                value -= 150

        return value

    non_picked = [c for c in candidates if c.get("url") not in picked_urls]
    if not non_picked:
        raise RuntimeError("No articles found.")

    filtered_pool = [
        c for c in non_picked
        if not is_blocked_niche_text(
            f"{c.get('title', '')} {c.get('summary', '')} {c.get('url', '')}"
        )
        or (
            query
            and query
            in f"{c.get('title', '')} {c.get('summary', '')} {c.get('url', '')}".lower()
        )
    ]
    clean_pool = filtered_pool or non_picked

    fresh_pool = [c for c in clean_pool if c.get("url") not in used]
    ranked = sorted(
        fresh_pool or clean_pool,
        key=score,
        reverse=True,
    )

    top_slice = ranked[:min(5, len(ranked))]
    return random.choice(top_slice)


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
    source_name = article.get("source") or _infer_source_name(article.get("url", ""))
    article["source"] = source_name

    if article.get("url"):
        picked_urls.add(article["url"])

    if len(article.get("text", "")) < 200:
        log.warning(
            "Article is short; proceeding with available content."
        )

    research = analyze_entire_article(article)

    subject_tag = " ".join(
        part for part in (
            research.get("brand"),
            research.get("model"),
            research.get("dial"),
        )
        if clean_text(part)
    ) or article.get("title", "")

    if article.get("url"):
        save_used(
            article["url"],
            subject=subject_tag,
            source_name=source_name,
        )

    (WORK / "last_article_analysis.json").write_text(
        json.dumps(
            research,
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    script = generate_script(
        article,
        research,
        topic_query=TOPIC_QUERY,
        voice_style=VOICE_STYLE,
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

        if not voice:
            voice = article["title"]

        mp3 = scene_dir / f"scene_{index}.mp3"
        jpg = scene_dir / f"scene_{index}.jpg"
        ass = scene_dir / f"scene_{index}.ass"
        mp4 = scene_dir / f"scene_{index}.mp4"

        cue_timings = []
        tts_mp3(voice, mp3, timings_out=cue_timings, voice_style=VOICE_STYLE)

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
            cues=cue_timings,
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
        music_track=music_track,
    )

    caption = str(
        script.get("caption") or article["title"]
    ).strip()

    metadata = {
        "mode": "reel",
        "voice_style": VOICE_STYLE,
        "batch_index": batch_idx + 1,
        "batch_total": total_reels,
        "topic_query": TOPIC_QUERY,
        "article_source": source_name,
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
                "has_render": (scene_dir / f"scene_{index + 1}.jpg").exists(),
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
            "No watch articles discovered."
        )

    picked_urls = set()

    for index in range(REEL_COUNT):
        log.info(
            "GENERATING REEL %d/%d — topic=%r style=%s",
            index + 1,
            REEL_COUNT,
            TOPIC_QUERY,
            VOICE_STYLE,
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
import showcase; showcase.install(globals())
import viral; viral.install(globals())
import follow; follow.install(globals())
if __name__ == "__main__":
    main()
