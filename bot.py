#!/usr/bin/env python3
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
from urllib.parse import urljoin

import requests
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
REELS = ROOT / "reels"
USED_ARTICLES_FILE = REELS / "used_articles.json"

API_KEY = os.getenv("GEMINI_KEY", "").strip()
VOICE = os.getenv("TTS_VOICE", "en-US-AndrewNeural").strip()
FALLBACK_VOICES = ["en-US-AndrewNeural", "en-US-BrianNeural", "en-US-ChristopherNeural"]

IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_ACCESS_TOKEN = os.getenv("IG_ACCESS_TOKEN", "").strip()
PUBLIC_REEL_BASE_URL = os.getenv("PUBLIC_REEL_BASE_URL", "").strip().rstrip("/")
GH_TOKEN = os.getenv("GH_TOKEN", "").strip()
REPO = os.getenv("REPO", "").strip()

W, H, FPS = 1080, 1920, 30
MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash"]

HOOK_STYLES = [
    "Start with a sharp contrarian collector take or surprising tension from the story.",
    "Open on a specific technical or visual detail most people scroll right past.",
    "Start with a fast, high-stakes watch story hook naming the subject and why it matters now.",
    "Open with a direct comparison or expectation check that pulls the viewer in immediately.",
    "Start with a punchy archival or craftsmanship angle that makes the first 3 seconds impossible to skip.",
]

BAD_URL_TOKENS = (
    "logo", "avatar", "icon", "sprite", "author", "badge",
    "collage", "comparison", "banner", "header", "sponsor", "promo",
    "newsletter", "shop-banner", "related"
)

SESSION = requests.Session()
SESSION.headers.update({
    "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Referer": "https://www.hodinkee.com/",
})

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
log = logging.getLogger("chrono")


def run(cmd, timeout=240):
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=timeout)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed: {' '.join(map(str, cmd))}\n{res.stderr[-2000:]}")
    return res


def clean_text(raw):
    txt = html.unescape(str(raw or ""))
    txt = re.sub(r"<[^>]+>", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


class HodinkeePageParser(HTMLParser):
    SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "footer", "header", "aside"}

    def __init__(self, base_url):
        super().__init__()
        self.base_url = base_url
        self.skip_depth = 0
        self.in_p = False
        self.in_h1 = False
        self.h1_parts = []
        self.cur_p = []
        self.paragraphs = []
        self.images = []
        self._seen_imgs = set()
        self.article_links = []
        self.title = ""

    def _add_image(self, raw_u, meta_hint=""):
        if not raw_u or raw_u.startswith("data:"):
            return
        full_u = urljoin(self.base_url, raw_u.strip())
        low_u = full_u.lower()
        if "hodinkee" in low_u and not any(bad in low_u for bad in BAD_URL_TOKENS):
            if full_u not in self._seen_imgs:
                self._seen_imgs.add(full_u)
                self.images.append({"url": full_u, "meta": f"{full_u} {meta_hint}".lower()})

    def handle_starttag(self, tag, attrs):
        t = tag.lower()
        attr_map = dict(attrs)
        if t in self.SKIP_TAGS:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return

        if t == "h1":
            self.in_h1 = True
            self.h1_parts = []
        elif t == "p":
            self.in_p = True
            self.cur_p = []
        elif t == "img":
            alt = clean_text(attr_map.get("alt") or "")
            title_attr = clean_text(attr_map.get("title") or "")
            recent_ctx = " ".join(self.paragraphs[-2:])[-240:]
            meta = f"{alt} {title_attr} {recent_ctx}"
            for key in ("src", "data-src", "data-lazy-src", "data-original"):
                raw_u = (attr_map.get(key) or "").strip()
                if raw_u:
                    self._add_image(raw_u, meta)
                    break
        elif t == "a":
            href = (attr_map.get("href") or "").strip()
            if href:
                full_h = urljoin(self.base_url, href)
                if "hodinkee.com/" in full_h and re.search(r"/20\d\d/\d{1,2}/\d{1,2}/", full_h):
                    if full_h not in self.article_links:
                        self.article_links.append(full_h)

    def handle_endtag(self, tag):
        t = tag.lower()
        if t in self.SKIP_TAGS and self.skip_depth:
            self.skip_depth -= 1
            return
        if t == "h1" and self.in_h1:
            self.in_h1 = False
            self.title = clean_text("".join(self.h1_parts))
        elif t == "p" and self.in_p:
            self.in_p = False
            txt = clean_text("".join(self.cur_p))
            if len(txt) >= 35:
                self.paragraphs.append(txt)

    def handle_data(self, data):
        if self.skip_depth:
            return
        if self.in_h1:
            self.h1_parts.append(data)
        elif self.in_p:
            self.cur_p.append(data)


def load_used_urls():
    if USED_ARTICLES_FILE.exists():
        try:
            data = json.loads(USED_ARTICLES_FILE.read_text(encoding="utf-8"))
            if isinstance(data, list):
                return set(data)
        except Exception:
            pass
    return set()


def save_used_url(url):
    used = load_used_urls()
    if url:
        used.add(url)
        REELS.mkdir(parents=True, exist_ok=True)
        USED_ARTICLES_FILE.write_text(json.dumps(sorted(used)[-150:], indent=2), encoding="utf-8")


def fetch_hodinkee_candidates():
    candidates = []
    seen = set()

    try:
        r = SESSION.get("https://www.hodinkee.com/articles/rss.xml", timeout=20)
        if r.ok and "<item>" in r.text:
            root = ET.fromstring(r.content)
            for item in root.findall(".//item"):
                title = clean_text(item.findtext("title"))
                link = (item.findtext("link") or "").strip()
                desc = clean_text(item.findtext("description"))
                if link and link not in seen:
                    seen.add(link)
                    candidates.append({"title": title or "Hodinkee Story", "url": link, "summary": desc[:800]})
    except Exception as exc:
        log.warning("Hodinkee RSS fetch skipped: %s", exc)

    try:
        r = SESSION.get("https://www.hodinkee.com/latest", timeout=20)
        if r.ok:
            parser = HodinkeePageParser("https://www.hodinkee.com/latest")
            parser.feed(r.text)
            for link in parser.article_links[:16]:
                if link not in seen:
                    seen.add(link)
                    candidates.append({"title": "Hodinkee Article", "url": link, "summary": ""})
    except Exception as exc:
        log.warning("Hodinkee /latest fetch skipped: %s", exc)

    return candidates[:16]


def scrape_hodinkee_article(cand):
    url = cand["url"]
    try:
        r = SESSION.get(url, timeout=25)
        r.raise_for_status()
        parser = HodinkeePageParser(r.url)
        parser.feed(r.text)
        body = " ".join(parser.paragraphs[:14])[:5500]
        title = parser.title or cand.get("title") or "Hodinkee Watch Story"
        images = parser.images[:18]
        return {
            "title": title,
            "url": r.url,
            "text": body or cand.get("summary") or title,
            "images": images,
        }
    except Exception as exc:
        log.warning("Could not fetch Hodinkee article %s: %s", url, exc)
        return {
            "title": cand.get("title") or "Hodinkee Watch Story",
            "url": url,
            "text": cand.get("summary") or cand.get("title") or "Hodinkee watchmaking story.",
            "images": [],
        }


def fallback_script(article, hook_style):
    title = article["title"][:65]
    return {
        "title": title,
        "caption": f"{title} via Hodinkee #watches #horology #watchmaking #hodinkee",
        "scenes": [
            {"voice": f"Most people skim right past {title}, and miss why it actually matters.", "view": "front", "photo_hint": title},
            {"voice": "Look at the dial layout, hands, and spacing—every proportion is deliberate.", "view": "front", "photo_hint": "dial"},
            {"voice": "Flip it over and look closer at the case, finishing, and craftsmanship behind the scenes.", "view": "back", "photo_hint": "caseback movement"},
            {"voice": "On the wrist, proportions and balance either make a piece unforgettable or hold it back.", "view": "back", "photo_hint": "wrist profile"},
            {"voice": "Is this one going straight onto your wishlist, or is it a pass for you?", "view": "front", "photo_hint": title},
        ],
    }


def summarize_article_to_script(article, hook_style):
    if not API_KEY:
        return fallback_script(article, hook_style)

    img_hints = [im.get("meta", "")[:120] for im in (article.get("images") or [])[:8]]
    prompt = (
        "Summarize this Hodinkee watch article into a 5-scene Instagram Reel script "
        "(about 40-50 seconds total spoken out loud). Stay strictly grounded in the article.\n"
        f"HOOK STYLE FOR SCENE 1: {hook_style}\n"
        "CRITICAL RULES:\n"
        "1. Every scene's 'voice' MUST match 'photo_hint' and the article—never invent or name a watch brand, "
        "model, or precious metal unless it is actually in the article and matches the scene's subject.\n"
        "2. Keep 'voice' conversational, punchy, and natural to read aloud—no 'In the world of watches...'.\n"
        "3. End scene 5 with an engaging viewer question.\n"
        "For each scene, include:\n"
        "- 'voice': spoken narration\n"
        "- 'view': 'front' or 'back'\n"
        "- 'photo_hint': short keywords describing the watch/subject/view shown during that line\n"
        "Return ONLY valid JSON with keys: title, caption, scenes (list of 5 dicts).\n\n"
        f"Title: {article['title']}\n"
        f"URL: {article['url']}\n"
        f"Available Image Contexts: {img_hints}\n"
        f"Article: {article['text'][:3800]}"
    )

    for model in MODELS:
        for attempt in range(2):
            try:
                resp = SESSION.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    params={"key": API_KEY},
                    json={
                        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                        "generationConfig": {"responseMimeType": "application/json"},
                    },
                    timeout=45,
                )
                if resp.status_code in (429, 500, 502, 503, 504):
                    time.sleep(6 * (attempt + 1))
                    continue
                if not resp.ok:
                    break
                parts = resp.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
                raw = "".join(p.get("text", "") for p in parts).strip()
                raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", raw, flags=re.I)
                data = json.loads(raw[raw.find("{") : raw.rfind("}") + 1])
                scenes = data.get("scenes") or []
                if len(scenes) >= 3:
                    data["scenes"] = scenes[:5]
                    return data
            except Exception as exc:
                log.warning("Gemini (%s) error: %s", model, exc)
                time.sleep(3)

    return fallback_script(article, hook_style)


def make_clean_backdrop(out_jpg, seed=0):
    palettes = [(14, 16, 21), (18, 16, 14), (12, 18, 23)]
    im = Image.new("RGB", (W, H), palettes[seed % len(palettes)])
    draw = ImageDraw.Draw(im)
    draw.rectangle((110, 340, W - 110, H - 340), outline=(44, 48, 58), width=2)
    draw.line((220, 960, W - 220, 960), fill=(212, 170, 82), width=3)
    im.save(out_jpg, format="JPEG", quality=95)


def is_mostly_white_cutout(im):
    small = im.resize((64, 64), Image.Resampling.BILINEAR)
    pixels = list(small.getdata())
    bright = sum(1 for r, g, b in pixels if r > 242 and g > 242 and b > 242)
    return (bright / max(1, len(pixels))) > 0.52


def compose_editorial_frame(src_im, out_jpg):
    work_im = src_im
    if is_mostly_white_cutout(work_im):
        w, h = work_im.size
        crop_margin_x = int(w * 0.08)
        crop_margin_y = int(h * 0.08)
        if w - 2 * crop_margin_x > 240 and h - 2 * crop_margin_y > 240:
            work_im = work_im.crop((crop_margin_x, crop_margin_y, w - crop_margin_x, h - crop_margin_y))

    bg = work_im.resize((W, H), Image.Resampling.LANCZOS).filter(ImageFilter.GaussianBlur(radius=34))
    dark_overlay = Image.new("RGB", (W, H), (10, 12, 16))
    bg = Image.blend(bg, dark_overlay, alpha=0.74)

    frame_max_w = 880
    frame_max_h = 1120
    scale = min(
        frame_max_w / max(1, work_im.width),
        frame_max_h / max(1, work_im.height),
        1.2,
    )
    fit_w = max(240, int(round(work_im.width * scale)))
    fit_h = max(240, int(round(work_im.height * scale)))
    fg = work_im.resize((fit_w, fit_h), Image.Resampling.LANCZOS)

    pad = 14
    box_w = fit_w + pad * 2
    box_h = fit_h + pad * 2
    bx = (W - box_w) // 2
    by = (H - box_h) // 2 - 45

    card = Image.new("RGB", (box_w, box_h), (24, 27, 34))
    card.paste(fg, (pad, pad))

    draw = ImageDraw.Draw(bg)
    draw.rectangle((bx - 2, by - 2, bx + box_w + 1, by + box_h + 1), outline=(78, 84, 98), width=2)
    bg.paste(card, (bx, by))
    bg.save(out_jpg, format="JPEG", quality=95)


def is_single_subject_photo(im):
    if im.width < 360 or im.height < 260:
        return False
    if im.width > im.height * 1.85 and im.height < 950:
        return False
    return True


def rank_images_for_scene(img_entries, view_pref, photo_hint, article_title=""):
    stop_words = {"the", "and", "for", "with", "from", "watch", "watches", "hodinkee", "look", "closer", "this", "that"}
    hint_tokens = set(re.findall(r"[a-z0-9]{3,}", f"{photo_hint} {view_pref}".lower())) - stop_words
    title_tokens = set(re.findall(r"[a-z0-9]{3,}", article_title.lower())) - stop_words
    back_tokens = {"back", "caseback", "movement", "calibre", "caliber", "rotor", "profile", "clasp", "lug", "bench", "maker"}

    def score_entry(idx_and_item):
        idx, item = idx_and_item
        meta = item.get("meta", "")
        meta_tokens = set(re.findall(r"[a-z0-9]{3,}", meta))
        hint_overlap = len(hint_tokens & meta_tokens)
        title_overlap = len(title_tokens & meta_tokens)
        view_bonus = 0
        if view_pref == "back":
            if any(bt in meta for bt in back_tokens) or idx >= 1:
                view_bonus = 2
        else:
            if idx == 0:
                view_bonus = 2
        return (-(hint_overlap * 6 + title_overlap * 3 + view_bonus), idx)

    return [item for _, item in sorted(enumerate(img_entries), key=score_entry)]


def download_hodinkee_photo(img_entries, view_pref, photo_hint, out_jpg, used_urls, article_title="", seed=0):
    ranked = rank_images_for_scene(img_entries, view_pref, photo_hint, article_title=article_title)

    # First pass: prefer unused photos that match hint/title tokens
    for item in ranked:
        url = item.get("url") or ""
        if not url or url in used_urls:
            continue
        try:
            r = SESSION.get(url, timeout=25)
            if not r.ok or len(r.content) < 15000:
                continue
            tmp = out_jpg.with_suffix(".tmp")
            tmp.write_bytes(r.content)
            try:
                with Image.open(tmp) as im:
                    rgb = im.convert("RGB")
                    if is_single_subject_photo(rgb):
                        compose_editorial_frame(rgb, out_jpg)
                        used_urls.add(url)
                        tmp.unlink(missing_ok=True)
                        log.info("HODINKEE PHOTO (%s | %s): %s", view_pref, photo_hint, url)
                        return
            except Exception:
                pass
            tmp.unlink(missing_ok=True)
        except Exception as exc:
            log.warning("Hodinkee image download failed (%s): %s", url, exc)

    # Second pass: if article has few valid images, reuse best-ranked valid image rather than pulling unrelated items
    for item in ranked:
        url = item.get("url") or ""
        if not url:
            continue
        try:
            r = SESSION.get(url, timeout=25)
            if not r.ok or len(r.content) < 15000:
                continue
            tmp = out_jpg.with_suffix(".tmp")
            tmp.write_bytes(r.content)
            try:
                with Image.open(tmp) as im:
                    rgb = im.convert("RGB")
                    if is_single_subject_photo(rgb):
                        compose_editorial_frame(rgb, out_jpg)
                        tmp.unlink(missing_ok=True)
                        log.info("HODINKEE REUSED PHOTO (%s | %s): %s", view_pref, photo_hint, url)
                        return
            except Exception:
                pass
            tmp.unlink(missing_ok=True)
        except Exception:
            pass

    make_clean_backdrop(out_jpg, seed=seed)


def tts_mp3(text, out_mp3):
    voices_to_try = [VOICE] + [v for v in FALLBACK_VOICES if v != VOICE]
    for voice_name in voices_to_try:
        for attempt in range(2):
            try:
                run(["edge-tts", "--voice", voice_name, "--text", text, "--write-media", str(out_mp3)], timeout=90)
                if out_mp3.exists() and out_mp3.stat().st_size > 1000:
                    return
            except Exception as exc:
                log.warning("edge-tts (%s) attempt %d failed: %s", voice_name, attempt + 1, exc)
                time.sleep(2 * (attempt + 1))

    run([
        "ffmpeg", "-y", "-f", "lavfi", "-i", "anullsrc=r=44100:cl=stereo",
        "-t", "6", "-c:a", "libmp3lame", "-b:a", "128k", str(out_mp3),
    ], timeout=30)


def audio_duration(mp3):
    res = subprocess.run(["ffmpeg", "-i", str(mp3)], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30)
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", res.stderr)
    return max(2.0, int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))) if m else 8.0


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
        "Style: Caption,DejaVu Sans,58,&H00FFFFFF,&H0000FFFF,&H00101010,&H99000000,1,0,0,0,100,100,0,0,1,4,2,2,100,100,430,1\n"
        "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
    )
    out_ass.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def render_scene_clip(jpg_path, mp3_path, ass_path, dur, out_mp4, idx):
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
        f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':d={total_frames}:s={W}x{H}:fps={FPS},"
        f"subtitles={ass_path.as_posix()},format=yuv420p,setsar=1"
    )

    # Subtle ambient harmonic background bed layered gently beneath narration
    music_filter = (
        f"[1:a]aformat=sample_fmts=fltp:sample_rates=44100:channel_layouts=stereo,volume=1.0[voice];"
        f"aevalsrc='0.035*sin(2*PI*110*t)+0.025*sin(2*PI*164.81*t)+0.020*sin(2*PI*220*t)+0.015*sin(2*PI*277.18*t)':"
        f"s=44100:c=stereo:d={dur:.3f},afade=t=in:st=0:d=0.6,afade=t=out:st={max(0.0, dur-0.8):.3f}:d=0.8[music];"
        f"[voice][music]amix=inputs=2:duration=first:weights=1.0 0.28:normalize=0[aout]"
    )

    run([
        "ffmpeg", "-y",
        "-loop", "1", "-i", str(jpg_path),
        "-i", str(mp3_path),
        "-filter_complex", f"{vf}[vout];{music_filter}",
        "-map", "[vout]",
        "-map", "[aout]",
        "-t", f"{dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-shortest", str(out_mp4),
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
        f"https://graph.instagram.com/v22.0/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption[:2200],
            "share_to_feed": "true",
            "access_token": IG_ACCESS_TOKEN,
        },
        timeout=30,
    )
    create_r.raise_for_status()
    creation_id = create_r.json().get("id")
    if not creation_id:
        raise RuntimeError(f"Instagram container creation returned no id: {create_r.text}")

    for _ in range(36):
        time.sleep(10)
        status_r = SESSION.get(
            f"https://graph.instagram.com/v22.0/{creation_id}",
            params={"fields": "status_code", "access_token": IG_ACCESS_TOKEN},
            timeout=20,
        )
        status_r.raise_for_status()
        code = status_r.json().get("status_code")
        if code == "FINISHED":
            break
        if code == "ERROR":
            raise RuntimeError(f"Instagram Reel container error: {status_r.text}")
    else:
        raise RuntimeError("Instagram Reel container timed out waiting for FINISHED")

    pub_r = SESSION.post(
        f"https://graph.instagram.com/v22.0/{IG_USER_ID}/media_publish",
        data={"creation_id": creation_id, "access_token": IG_ACCESS_TOKEN},
        timeout=30,
    )
    pub_r.raise_for_status()
    log.info("PUBLISHED TO INSTAGRAM REELS: %s", pub_r.json())


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    REELS.mkdir(parents=True, exist_ok=True)

    candidates = fetch_hodinkee_candidates()
    used_history = load_used_urls()
    fresh = [c for c in candidates if c.get("url") not in used_history]
    pool = fresh or candidates

    if pool:
        chosen = random.choice(pool)
    else:
        chosen = {
            "title": "Inside Modern Watchmaking",
            "url": "https://www.hodinkee.com/latest",
            "summary": "Hodinkee watchmaking coverage.",
        }

    hook_style = random.choice(HOOK_STYLES)
    article = scrape_hodinkee_article(chosen)
    save_used_url(article.get("url"))

    script = summarize_article_to_script(article, hook_style)

    run_id = hashlib.sha256(f"{datetime.now(timezone.utc).isoformat()}-{article['url']}".encode()).hexdigest()[:10]
    scene_dir = WORK / run_id
    scene_dir.mkdir(parents=True, exist_ok=True)

    used_urls = set()
    scene_mp4s = []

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
        download_hodinkee_photo(
            article.get("images") or [],
            view_pref,
            photo_hint,
            jpg,
            used_urls,
            article_title=article.get("title") or "",
            seed=idx,
        )
        write_ass(voice_text, dur, ass)
        render_scene_clip(jpg, mp3, ass, dur, out_mp4, idx)
        scene_mp4s.append(out_mp4)

    concat_txt = scene_dir / "concat.txt"
    concat_txt.write_text("".join(f"file '{p.resolve()}'\n" for p in scene_mp4s), encoding="utf-8")

    out_name = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-hodinkee-reel.mp4"
    final_mp4 = REELS / out_name

    run([
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "19", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart",
        str(final_mp4),
    ], timeout=240)

    caption = str(script.get("caption") or "").strip()
    (REELS / out_name.replace(".mp4", ".json")).write_text(
        json.dumps(
            {
                "title": script.get("title"),
                "caption": caption,
                "article_url": article["url"],
                "hook_style": hook_style,
                "script": script,
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    if IG_USER_ID and IG_ACCESS_TOKEN:
        hosted_url = upload_release_asset(final_mp4) or (f"{PUBLIC_REEL_BASE_URL}/{out_name}" if PUBLIC_REEL_BASE_URL else "")
        publish_reel_to_instagram(hosted_url, caption)
    else:
        publish_reel_to_instagram("", caption)

    log.info("DONE: %s", final_mp4)


if __name__ == "__main__":
    main()
