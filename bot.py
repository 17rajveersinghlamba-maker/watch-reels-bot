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
from urllib.parse import quote

import requests

# ============================== CONFIG ==================================

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
REELS = ROOT / "reels"
HISTORY_FILE = ROOT / "history.json"

API_KEY = os.getenv("GEMINI_KEY", "").strip()
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite").strip()
PREFERRED_MODELS = [
    MODEL,
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.1-flash-lite",
]

MAX_REELS = int(os.getenv("MAX_STORIES_PER_RUN", "1"))
MAX_CANDIDATES = int(os.getenv("MAX_CANDIDATES", "24"))
SCENES_MIN = 5
SCENES_MAX = 7
SHOTS_PER_SCENE = 3
FPS = 30
WIDTH = 1080
HEIGHT = 1920
VOICE = os.getenv("TTS_VOICE", "en-US-AndrewNeural")
MAX_ARTICLE_CHARS = 12000

NEWS_QUERIES = [
    "watchmaking horology watch industry news",
    "luxury watch industry news",
    "Rolex watch news",
    "Omega watch news",
    "independent watchmaker news",
    "vintage watch auction news",
    "watch movement innovation",
    "watch controversy collectors",
    "new mechanical watch release",
]

VISUAL_FALLBACKS = [
    "mechanical watch movement macro",
    "watchmaker repairing mechanical watch",
    "luxury wristwatch macro photography",
    "watch dial close up",
    "automatic watch rotor macro",
    "watch gears escapement macro",
    "vintage wristwatch detail",
]

MIN_IMAGE_BYTES = 12000
MAX_IMAGE_SEARCH_RESULTS = 25
RETRY_FAILED_STORIES = True

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "TheChronoArchive/2.3 (automated documentary research; GitHub repository)"
})

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)
log = logging.getLogger("chrono")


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

    response = http_get(url, timeout=35)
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
        "roadside dispute", "shot dead", "crime group", "seized"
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
        "g-shock", "swatch"
    ]
    if any(term in text for term in horology_terms):
        return True

    # Bare "watch" requires an explicit watch noun/industry context so verbs like
    # "stops to watch" don't slip through.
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
        response = SESSION.get(url, timeout=25, allow_redirects=True)
        return response.url
    except Exception:
        return url


def extract_article(item):
    original_url = item["url"]
    final_url = unwrap_news_url(original_url)

    candidates = [final_url]
    if final_url != original_url:
        candidates.append(original_url)

    for url in candidates:
        try:
            response = SESSION.get(url, timeout=25, allow_redirects=True)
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

            if len(text) > 500:
                return {
                    "article_url": response.url,
                    "article_text": text[:MAX_ARTICLE_CHARS],
                    "article_extracted": True,
                }

        except Exception as exc:
            log.warning("Article extraction failed: %s", exc)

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
            timeout=30,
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
        log.info("Available Gemini models: %s", models[:12])
        return models
    except Exception as exc:
        log.warning("ListModels error: %s", exc)
        return []


def resolve_gemini_models():
    discovered = list_gemini_models()
    ordered = []
    for m in PREFERRED_MODELS:
        if m and m not in ordered and (not discovered or m in discovered):
            ordered.append(m)
    for m in discovered:
        if m not in ordered and ("flash" in m or "pro" in m):
            ordered.append(m)
    return ordered or [m for m in PREFERRED_MODELS if m]


def gemini(prompt, temperature=None, retries=3):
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
                "maxOutputTokens": 8192,
            },
        }
        if temperature is not None and "flash-lite" not in model_name and not model_name.startswith("gemini-4"):
            payload["generationConfig"]["temperature"] = temperature

        for attempt in range(retries):
            try:
                response = SESSION.post(
                    endpoint,
                    params={"key": API_KEY},
                    json=payload,
                    timeout=120,
                )

                if response.status_code in (429, 500, 502, 503, 504):
                    err = RuntimeError(f"Gemini {model_name} temporary {response.status_code}: {response.text[:400]}")
                    last_err = err
                    log.warning("%s (retry %d)", err, attempt + 1)
                    time.sleep(3 * (attempt + 1))
                    continue

                if response.status_code == 404:
                    last_err = RuntimeError(f"Gemini {model_name} 404: {response.text[:300]}")
                    log.warning("Gemini model %s not found; trying next model", model_name)
                    break

                if not response.ok:
                    err = RuntimeError(f"Gemini {model_name} {response.status_code}: {response.text[:1800]}")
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
                log.warning("Gemini %s attempt %d failed: %s", model_name, attempt + 1, exc)
                time.sleep(3 * (attempt + 1))

    raise RuntimeError(f"Gemini retries exhausted: {last_err}")


SCRIPT_PROMPT = """
You are the head writer, researcher and creative director of THE CHRONO ARCHIVE.

You create genuinely entertaining, fast-moving watch documentaries for Instagram Reels.

RULES:
- Use the article evidence provided. Do not invent facts, prices, dates, quotes,
  historical context, claims, motivations, specifications, or controversies.
- If the source is thin, write carefully around the verified facts or return skip=true.
- Never manufacture a quote.
- No boring encyclopedia narration.
- No "In the world of watches..."
- No fake dramatic filler.
- Make the script feel like a knowledgeable friend telling a wild story.
- Include dry humor, clever comparisons, surprising observations and personality.
- Humor must not undermine factual accuracy.
- Avoid repetitive "luxury meets innovation" phrases.
- Narration must be easy to say out loud.
- Target 50–65 seconds total narration.
- Build a strong opening hook in the first sentence.
- Every scene must move the story forward.
- Make the final line a clever or genuinely interesting question for viewers.
- Use actual named subjects/models/events when supported by the article.

VISUAL DIRECTOR:
Every scene needs THREE distinct shot descriptions.
Visuals must directly match what is being narrated.
Prefer concrete image searches such as:
- exact watch model on wrist
- named movement caliber
- watchmaker's workshop
- relevant brand factory or building
- specific dial, case, crown, rotor, escapement
- actual auction/event subject
- watch collection details
- relevant historic imagery

Do not use the same generic "luxury watch on black background" query repeatedly.
Don't suggest abstract visuals or text-based graphics as image queries.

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
       "specific image query 1",
       "specific image query 2",
       "specific image query 3"
     ]
   }
 ],
 "sources": [
   {"title":"source title","url":"exact supplied URL"}
 ]
}

If the article cannot support a meaningful watch story:
{"skip":true,"reason":"why"}
"""


def create_script(research):
    prompt = (
        SCRIPT_PROMPT
        + "\n\nRESEARCH PACKAGE:\n"
        + json.dumps(research, ensure_ascii=False, indent=2)
    )
    return gemini(prompt)


# ============================== IMAGE SEARCH ==============================

def commons_search(query):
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
        "iiurlwidth": 1600,
    }

    response = SESSION.get(endpoint, params=params, timeout=40)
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

        artist = clean_html(metadata.get("Artist", {}).get("value", ""))
        description = clean_html(metadata.get("ImageDescription", {}).get("value", ""))
        credit = clean_html(metadata.get("Credit", {}).get("value", ""))

        if not url or not license_name:
            continue

        title_words = tokenize(title)
        desc_words = tokenize(description)
        overlap = len(query_words & title_words) * 5 + len(query_words & desc_words)
        results.append({
            "url": url,
            "title": title,
            "license": license_name,
            "artist": artist[:300],
            "credit": credit[:300],
            "description": description[:500],
            "score": overlap,
        })

    results.sort(key=lambda x: x["score"], reverse=True)
    return results


def image_search_queries(query):
    q = query.strip()
    return [q, q + " close up", q + " detail"]


def download_image(query, outfile, used_urls):
    for attempt_query in image_search_queries(query):
        try:
            choices = [c for c in commons_search(attempt_query) if c["url"] not in used_urls]
            if not choices:
                log.info("No unused Commons results: %s", attempt_query)
                continue

            top = choices[:min(8, len(choices))]
            if any(c["score"] > 0 for c in top):
                top = [c for c in top if c["score"] > 0] or top

            choice = random.choice(top[:min(4, len(top))])
            response = SESSION.get(choice["url"], timeout=45)
            response.raise_for_status()

            if len(response.content) < MIN_IMAGE_BYTES:
                continue

            outfile.write_bytes(response.content)
            used_urls.add(choice["url"])
            log.info("IMAGE: %s | %s | license=%s", attempt_query, choice["title"], choice["license"])
            return choice

        except Exception as exc:
            log.warning("Visual search failed (%s): %s", attempt_query, exc)

    return None


def download_visual_with_fallback(query, outfile, used_urls):
    image = download_image(query, outfile, used_urls)
    if image:
        return image

    for fallback in VISUAL_FALLBACKS:
        image = download_image(fallback, outfile, used_urls)
        if image:
            image["fallback_for"] = query
            return image

    return None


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


def concat_video_files(files, output, reencode=True, keep_audio=False):
    list_file = output.with_suffix(".concat.txt")
    list_file.write_text(
        "".join(f"file '{str(p).replace(chr(39), chr(39)+chr(92)+chr(39)+chr(39))}'\n" for p in files),
        encoding="utf-8"
    )

    if reencode:
        audio_args = ["-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2"] if keep_audio else ["-an"]
        run([
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(list_file),
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "22",
            "-pix_fmt", "yuv420p",
            *audio_args,
            "-movflags", "+faststart",
            str(output),
        ], timeout=300)
    else:
        run([
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(list_file),
            "-c", "copy",
            str(output),
        ], timeout=240)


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

    shot_total = min(3, max(2, len(queries)))
    shot_durations = [audio_duration / shot_total] * shot_total
    shots = []
    scene_credits = []

    for shot_index in range(shot_total):
        query = queries[shot_index]
        image_file = story_dir / f"scene_{index}_shot_{shot_index}.jpg"

        credit = download_visual_with_fallback(query, image_file, used_urls)
        if not credit:
            raise RuntimeError(f"No usable licensed visual for query: {query}")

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
    concat_video_files(shots, silent_scene, reencode=True, keep_audio=False)

    caption_file = story_dir / f"scene_{index}.ass"
    write_ass(voice_text, audio_duration, caption_file)

    final_scene = story_dir / f"scene_{index}_final.mp4"
    subtitle_filter = f"subtitles={caption_file.as_posix()}"
    run([
        "ffmpeg", "-y",
        "-i", str(silent_scene),
        "-i", str(audio_file),
        "-vf", subtitle_filter,
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-t", f"{audio_duration:.3f}",
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-crf", "22",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-ar", "44100",
        "-ac", "2",
        "-shortest",
        str(final_scene),
    ], timeout=240)

    credit_log.extend(scene_credits)
    return final_scene, audio_duration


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
    scene_files = []
    total_duration = 0

    for index, scene in enumerate(scenes, 1):
        scene_file, scene_duration = render_scene(scene, index, story_dir, used_urls, credits)
        scene_files.append(scene_file)
        total_duration += scene_duration

    if len(scene_files) < SCENES_MIN:
        raise RuntimeError("Not enough rendered scenes")

    title = str(script.get("title", item["title"]))
    caption = str(script.get("caption", "")).strip()

    output_name = (
        now_utc().strftime("%Y%m%d-%H%M%S")
        + "-"
        + slugify(title)
        + ".mp4"
    )

    final_video = REELS / output_name
    concat_video_files(scene_files, final_video, reencode=True, keep_audio=True)

    if not final_video.exists() or final_video.stat().st_size < 100000:
        raise RuntimeError("Output MP4 missing or suspiciously small")

    final_duration = media_duration(final_video)
    if final_duration < 30:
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
        "scene_count": len(scene_files),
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
    log.info("SCENES: %d | SHOTS: %d", len(scene_files), len(credits))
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
