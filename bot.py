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
from pathlib import Path
from urllib.parse import quote

import requests
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
WORK = ROOT / "work"
REELS = ROOT / "reels"

API_KEY = os.getenv("GEMINI_KEY", "").strip()
PEXELS_KEY = os.getenv("PEXELS_API_KEY", "").strip()
FAL_KEY = os.getenv("FAL_KEY", "").strip()
FAL_I2V_MODEL = os.getenv("FAL_I2V_MODEL", "fal-ai/kling-video/v2/master/image-to-video").strip()
VOICE = os.getenv("TTS_VOICE", "en-US-AndrewNeural").strip()

W, H, FPS = 1080, 1920, 30
MODELS = ["gemini-flash-latest", "gemini-flash-lite-latest", "gemini-2.5-flash"]

QUERIES = [
    "luxury watch news",
    "Rolex Omega watch news",
    "mechanical watch release news",
    "watch auction horology news",
]

BAD_WORDS = (
    "smartwatch", "galaxy watch", "apple watch", "fitbit", "garmin",
    "painting", "drawing", "sketch", "stamp", "coin", "poster", "diagram",
    "map", "screenshot", "collage", "book"
)

GOOD_WORDS = (
    "watch", "wristwatch", "chronograph", "calibre", "caliber", "movement",
    "escapement", "tourbillon", "dial", "bezel", "crown", "rotor", "omega",
    "speedmaster", "seamaster", "rolex", "submariner", "seiko", "cartier", "tudor"
)

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "TheChronoArchive/4.0 (GitHub Actions)"})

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


def fetch_news_items():
    items = []
    for q in QUERIES:
        try:
            url = f"https://news.google.com/rss/search?q={quote(q + ' when:21d')}&hl=en-US&gl=US&ceid=US:en"
            r = SESSION.get(url, timeout=25)
            r.raise_for_status()
            root = ET.fromstring(r.content)
            for el in root.findall(".//item"):
                title = clean_text(el.findtext("title"))
                link = (el.findtext("link") or "").strip()
                desc = clean_text(el.findtext("description"))
                low = f"{title} {desc}".lower()
                if title and link and any(k in low for k in ("watch", "rolex", "omega", "seiko", "cartier", "tudor", "chronograph", "horolog", "timepiece")):
                    if not any(bad in low for bad in ("to watch", "hot wheels", "smartwatch", "apple watch")):
                        items.append({"title": title, "url": link, "summary": desc[:600]})
        except Exception as exc:
            log.warning("RSS query failed (%s): %s", q, exc)
    random.shuffle(items)
    return items[:12]


def fallback_dual_script(story):
    title = story["title"].split(" - ")[0].strip()[:60] or "Watch Story"
    return {
        "title": title,
        "caption": f"{title} #watches #horology #watchmaking #luxurywatches",
        "scenes": [
            {
                "voice": f"Here is what is catching attention around {title}.",
                "watch_subject": "luxury mechanical wristwatch dial",
                "video_prompt": "Slow macro pan across a real mechanical wristwatch dial and hands, studio lighting, vertical 9:16."
            },
            {
                "voice": "Behind every headline in watches is real case design, movement craft, and collector hype.",
                "watch_subject": "mechanical watch movement gears",
                "video_prompt": "Smooth close-up movement across exposed watch gears and balance wheel, crisp macro focus, vertical 9:16."
            },
            {
                "voice": "Collectors look closely at dial details, proportions, and whether a release actually delivers.",
                "watch_subject": "chronograph wristwatch bezel pushers",
                "video_prompt": "Gentle camera glide along a steel chronograph watch case and bezel, sharp reflections, vertical 9:16."
            },
            {
                "voice": "Even small shifts in how a brand prices or drops a watch can stir up serious debate.",
                "watch_subject": "stainless steel diver watch",
                "video_prompt": "Slow dolly zoom onto a diver watch dial and rotating bezel in moody studio light, vertical 9:16."
            },
            {
                "voice": "Would you actually wear this on your wrist, or pass on it?",
                "watch_subject": "vintage wristwatch leather strap",
                "video_prompt": "Subtle pan across a classic wristwatch on a leather strap, warm lighting, vertical 9:16."
            },
        ],
    }


def generate_dual_script(story):
    if not API_KEY:
        return fallback_dual_script(story)

    prompt = (
        "Write a 5-scene Instagram Reel script (about 45-55 seconds total spoken out loud) for a watch channel.\n"
        "For EACH scene, provide:\n"
        "- 'voice': punchy spoken narration (no 'In the world of watches...', end scene 5 with a question)\n"
        "- 'watch_subject': a specific real watch/horology photo search term (like 'Omega Speedmaster watch', 'mechanical watch movement gears', 'stainless steel chronograph watch')\n"
        "- 'video_prompt': a short camera motion instruction for animating that real watch photo into an MP4 clip.\n"
        "Return ONLY valid JSON with keys: title, caption, scenes (list of 5 dicts with voice, watch_subject, video_prompt).\n\n"
        f"Headline: {story['title']}\nSummary: {story['summary']}"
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
                    timeout=50,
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

    return fallback_dual_script(story)


def get_font(size):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"):
        if os.path.exists(p):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                pass
    return ImageFont.load_default()


def make_card(text, out_jpg):
    cw, ch = 1260, 2240
    im = Image.new("RGB", (cw, ch), (14, 16, 22))
    draw = ImageDraw.Draw(im)
    draw.rectangle((120, 820, 300, 828), fill=(212, 170, 82))
    font = get_font(52)
    words = str(text).split()
    lines, cur = [], ""
    for w in words:
        test = f"{cur} {w}".strip()
        if draw.textbbox((0, 0), test, font=font)[2] <= cw - 240:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
            if len(lines) == 5:
                break
    if cur and len(lines) < 5:
        lines.append(cur)
    y = 870
    for ln in lines:
        draw.text((120, y), ln, fill=(245, 246, 248), font=font)
        y += 72
    im.save(out_jpg, format="JPEG", quality=92)


def save_valid_jpg(raw_bytes, out_jpg):
    tmp = out_jpg.with_suffix(".tmp")
    tmp.write_bytes(raw_bytes)
    try:
        with Image.open(tmp) as im:
            if im.width >= 450 and im.height >= 300:
                im.convert("RGB").save(out_jpg, format="JPEG", quality=92)
                tmp.unlink(missing_ok=True)
                return True
    except Exception:
        pass
    tmp.unlink(missing_ok=True)
    return False


def fetch_real_watch_photo(subject, out_jpg, used_urls):
    # 1. Optional Pexels API if PEXELS_API_KEY is set
    if PEXELS_KEY:
        try:
            r = SESSION.get(
                "https://api.pexels.com/v1/search",
                headers={"Authorization": PEXELS_KEY},
                params={"query": subject, "per_page": 8},
                timeout=20,
            )
            if r.ok:
                photos = list(r.json().get("photos") or [])
                random.shuffle(photos)
                for p in photos:
                    src = (p.get("src") or {})
                    url = src.get("large2x") or src.get("large") or ""
                    if url and url not in used_urls:
                        ir = SESSION.get(url, timeout=25)
                        if ir.ok and len(ir.content) > 15000 and save_valid_jpg(ir.content, out_jpg):
                            used_urls.add(url)
                            log.info("PHOTO (Pexels): %s", subject)
                            return
        except Exception as exc:
            log.warning("Pexels lookup failed: %s", exc)

    # 2. Filtered Wikimedia Commons search for real watches
    try:
        time.sleep(1.2)
        r = SESSION.get(
            "https://commons.wikimedia.org/w/api.php",
            params={
                "action": "query",
                "format": "json",
                "generator": "search",
                "gsrsearch": f"filetype:bitmap {subject} watch",
                "gsrnamespace": 6,
                "gsrlimit": 12,
                "prop": "imageinfo",
                "iiprop": "url|size|extmetadata",
                "iiurlwidth": 1400,
            },
            timeout=25,
        )
        if r.ok:
            pages = list((r.json().get("query") or {}).get("pages", {}).values())
            random.shuffle(pages)
            for page in pages:
                info = (page.get("imageinfo") or [{}])[0]
                meta = info.get("extmetadata") or {}
                url = info.get("thumburl") or info.get("url") or ""
                title = page.get("title", "")
                desc = clean_text(meta.get("ImageDescription", {}).get("value", ""))
                hay = f"{title} {desc}".lower()
                if not url or url in used_urls:
                    continue
                if any(b in hay for b in BAD_WORDS):
                    continue
                if not any(g in hay for g in GOOD_WORDS):
                    continue
                ir = SESSION.get(url, timeout=25)
                if ir.ok and len(ir.content) > 15000 and save_valid_jpg(ir.content, out_jpg):
                    used_urls.add(url)
                    log.info("PHOTO (Commons): %s -> %s", subject, title)
                    return
    except Exception as exc:
        log.warning("Commons lookup failed for %r: %s", subject, exc)

    make_card(subject, out_jpg)


def animate_photo_to_clip(jpg_path, video_prompt, dur, mp3_path, ass_path, out_mp4, idx):
    # Optional external image-to-video model via fal if FAL_KEY is provided
    if FAL_KEY:
        try:
            import fal_client
            os.environ["FAL_KEY"] = FAL_KEY
            img_url = fal_client.upload_file(str(jpg_path))
            res = fal_client.subscribe(
                FAL_I2V_MODEL,
                arguments={
                    "image_url": img_url,
                    "prompt": video_prompt,
                    "aspect_ratio": "9:16",
                    "duration": "5",
                },
            )
            clip_url = ((res or {}).get("video") or {}).get("url") or ""
            if clip_url:
                raw_clip = out_mp4.with_suffix(".raw.mp4")
                raw_clip.write_bytes(SESSION.get(clip_url, timeout=90).content)
                run([
                    "ffmpeg", "-y",
                    "-stream_loop", "-1", "-i", str(raw_clip),
                    "-i", str(mp3_path),
                    "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},subtitles={ass_path.as_posix()},fps={FPS},format=yuv420p",
                    "-t", f"{dur:.3f}",
                    "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
                    "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
                    "-shortest", str(out_mp4),
                ], timeout=180)
                return
        except Exception as exc:
            log.warning("fal image-to-video fallback to Ken Burns pan: %s", exc)

    cw, ch = 1260, 2240
    dx = 100 if idx % 2 == 0 else -100
    x0 = (cw - W) // 2 - dx // 2
    y0 = (ch - H) // 2
    vf = (
        f"scale={cw}:{ch}:force_original_aspect_ratio=increase,"
        f"crop={cw}:{ch}:(iw-{cw})/2:(ih-{ch})/2,"
        f"crop={W}:{H}:'{x0}+({dx})*(t/{dur:.3f})':{y0},"
        f"subtitles={ass_path.as_posix()},fps={FPS},format=yuv420p,setsar=1"
    )
    run([
        "ffmpeg", "-y",
        "-loop", "1", "-i", str(jpg_path),
        "-i", str(mp3_path),
        "-vf", vf,
        "-t", f"{dur:.3f}",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-shortest", str(out_mp4),
    ], timeout=180)


def tts_mp3(text, out_mp3):
    for attempt in range(3):
        try:
            run(["edge-tts", "--voice", VOICE, "--text", text, "--write-media", str(out_mp3)], timeout=90)
            if out_mp3.exists() and out_mp3.stat().st_size > 1000:
                return
        except Exception as exc:
            log.warning("edge-tts attempt %d/3 failed: %s", attempt + 1, exc)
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
    chunks = [" ".join(words[i : i + 4]) for i in range(0, len(words), 4)] or [text]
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
        "Style: Caption,DejaVu Sans,64,&H00FFFFFF,&H0000FFFF,&H00101010,&H99000000,1,0,0,0,100,100,0,0,1,4,2,2,80,80,320,1\n"
        "[Events]\nFormat: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n"
    )
    out_ass.write_text(header + "\n".join(events) + "\n", encoding="utf-8")


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    REELS.mkdir(parents=True, exist_ok=True)

    stories = fetch_news_items()
    story = stories[0] if stories else {"title": "Inside Modern Watchmaking", "url": "", "summary": "Mechanical watches."}
    visual_script = generate_dual_script(story)

    run_id = hashlib.sha256(f"{datetime.now(timezone.utc).isoformat()}-{story['title']}".encode()).hexdigest()[:10]
    scene_dir = WORK / run_id
    scene_dir.mkdir(parents=True, exist_ok=True)

    used_urls = set()
    scene_mp4s = []

    for idx, sc in enumerate(visual_script["scenes"][:5], 1):
        voice_text = str(sc.get("voice") or "").strip() or "Watchmakers keep pushing boundaries."
        subject = str(sc.get("watch_subject") or "mechanical wristwatch").strip()
        vid_prompt = str(sc.get("video_prompt") or f"Slow macro motion of {subject}, vertical 9:16.").strip()

        mp3 = scene_dir / f"s{idx}.mp3"
        jpg = scene_dir / f"s{idx}.jpg"
        ass = scene_dir / f"s{idx}.ass"
        out_mp4 = scene_dir / f"s{idx}.mp4"

        tts_mp3(voice_text, mp3)
        dur = audio_duration(mp3)
        fetch_real_watch_photo(subject, jpg, used_urls)
        write_ass(voice_text, dur, ass)
        animate_photo_to_clip(jpg, vid_prompt, dur, mp3, ass, out_mp4, idx)
        scene_mp4s.append(out_mp4)

    concat_txt = scene_dir / "concat.txt"
    concat_txt.write_text("".join(f"file '{p.resolve()}'\n" for p in scene_mp4s), encoding="utf-8")

    out_name = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-chrono-reel.mp4"
    final_mp4 = REELS / out_name

    run([
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0", "-i", str(concat_txt),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "22", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart",
        str(final_mp4),
    ], timeout=240)

    (REELS / out_name.replace(".mp4", ".json")).write_text(
        json.dumps({"title": visual_script.get("title"), "caption": visual_script.get("caption"), "script": visual_script, "story": story}, indent=2),
        encoding="utf-8",
    )
    log.info("DONE: %s", final_mp4)


if __name__ == "__main__":
    main()
