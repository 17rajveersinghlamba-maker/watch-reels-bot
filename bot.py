import asyncio
import html
import io
import json
import math
import os
import random
import re
import struct
import subprocess
import sys
import time
import urllib.parse
import wave
import xml.etree.ElementTree as ET

import edge_tts
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v24.0").strip()
VOICE_NAME = os.environ.get("VOICE_NAME", "en-GB-RyanNeural").strip()
PEXELS_API_KEY = os.environ.get("PEXELS_API_KEY", "").strip()

BRAND_NAME = "THE CHRONO ARCHIVE"
HANDLE = "@rajveersinghlamba1"
WIDTH, HEIGHT = 1080, 1920
FPS = 30
STATE_FILE = "episode_state.json"

RSS_FEEDS = [
    "https://www.hodinkee.com/articles/rss.xml",
    "https://wornandwound.com/feed/",
    "https://www.fratellowatches.com/feed/",
    "https://www.watchtime.com/feed/",
]

NORMIE_EPISODES = [
    {
        "hook": "A mechanical watch doesn't use a battery—and its heartbeat swings back and forth eighteen thousand times an hour.",
        "series_line": "Episode {ep} of breaking down what's happening in the watch world for normal people.",
        "body": "Inside the case, a tiny balance wheel acts like a pendulum on overdrive. Every swing lets a gear train release energy one tick at a time. No code, no charging cable—just spring tension and physics.",
        "punch": "Once you picture that little wheel swinging non-stop on your wrist, quartz feels way less magical.",
    },
    {
        "hook": "Most luxury watches lose or gain seconds every single day—and collectors actually celebrate it.",
        "series_line": "Episode {ep} of explaining watch stuff to normies without the snobby jargon.",
        "body": "Unlike a smartwatch synced to atomic clocks, a mechanical movement is shaped by gravity, temperature, and tiny friction. Keeping it within a few seconds a day takes serious engineering.",
        "punch": "Perfection is cheap on a screen. Consistency in pure metal is the flex.",
    },
    {
        "hook": "The red 'jewels' inside a watch aren't there to make it look expensive—they're high-tech bearings.",
        "series_line": "Episode {ep} of teaching you what's actually going on inside the watch scene.",
        "body": "Metal spinning on metal for years wears down fast. Watchmakers use synthetic ruby because it's crazy hard and super slick, holding a microscopic drop of oil right where gears pivot.",
        "punch": "Those tiny red stones are basically armor against friction.",
    },
    {
        "hook": "A real dive watch bezel only turns one way—and it's a lifesaver, not a quirk.",
        "series_line": "Episode {ep} of translating watch nerd rules for everyday people.",
        "body": "Divers line the bezel up with the minute hand to track elapsed time underwater. If you bump it by accident, it can only click forward to show less time left—never trick you into staying down too long.",
        "punch": "One-way clicks exist so a mistake never buys you fake oxygen.",
    },
]


def require_secrets():
    missing = [k for k, v in (("IG_USER_ID", IG_USER_ID), ("IG_TOKEN", IG_TOKEN)) if not v]
    if missing:
        raise RuntimeError("Missing GitHub Actions secrets: " + ", ".join(missing))


def load_episode_number():
    ep = 1
    if os.path.isfile(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
                ep = int(data.get("episode", 0)) + 1
        except Exception:
            ep = 1
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"episode": ep}, f)
    except Exception:
        pass
    return ep


def clean_text(raw):
    txt = html.unescape(raw or "")
    txt = re.sub(r"<[^>]+>", " ", txt)
    return re.sub(r"\s+", " ", txt).strip()


def extract_image_url(item, raw_xml=""):
    for elem in item.iter():
        tag = elem.tag.split("}")[-1].lower()
        if tag in ("content", "thumbnail", "enclosure"):
            url = (elem.attrib.get("url") or "").strip()
            if url.startswith("http") and any(ext in url.lower() for ext in (".jpg", ".jpeg", ".png", ".webp")):
                return url
    m = re.search(r'<img[^>]+src=["\'](https?://[^"\']+)["\']', raw_xml, re.IGNORECASE)
    return m.group(1).strip() if m else ""


def fetch_photos_from_feeds():
    fetched = []
    feeds = list(RSS_FEEDS)
    random.shuffle(feeds)
    for feed_url in feeds:
        try:
            resp = requests.get(
                feed_url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; ChronoArchiveBot/5.0)"},
                timeout=10,
            )
            if resp.status_code != 200 or not resp.text:
                continue
            root = ET.fromstring(resp.text)
            for item in root.findall(".//item")[:8]:
                title = clean_text(item.findtext("title"))
                desc = clean_text(item.findtext("description"))
                item_xml = ET.tostring(item, encoding="unicode", method="xml")
                img_url = extract_image_url(item, item_xml)
                if title and len(title) >= 12:
                    fetched.append((title, desc, img_url))
        except Exception:
            continue

    photos = []
    articles = []
    random.shuffle(fetched)
    for title, desc, img_url in fetched:
        articles.append((title, desc))
        if img_url and len(photos) < 3:
            try:
                ir = requests.get(
                    img_url,
                    headers={"User-Agent": "Mozilla/5.0 (compatible; ChronoArchiveBot/5.0)"},
                    timeout=10,
                )
                if ir.status_code == 200 and len(ir.content) > 15000:
                    im = Image.open(io.BytesIO(ir.content)).convert("RGB")
                    if im.width >= 350 and im.height >= 250:
                        photos.append(im)
            except Exception:
                continue
    return articles, photos


def build_episode_script(ep_num):
    """Alternates between recent watch-scene stories and plain-English normie explainers."""
    articles, photos = fetch_photos_from_feeds()
    scene_mode = (ep_num % 2 == 1) and bool(articles)

    if scene_mode:
        title, desc = articles[0]
        short_title = title[:78].rstrip(" .")
        clean_desc = desc[:135].rsplit(" ", 1)[0].rstrip(" .") if len(desc) > 45 else ""
        hook = f"Nobody saw this angle coming in the watch world—{short_title} just stirred up the whole scene."
        series_line = f"Episode {ep_num} of catching you up on what's actually happening in watches right now."
        body = (
            f"{clean_desc}."
            if clean_desc
            else "Collectors and watch nerds are immediately dissecting the proportions, movement choices, and whether the hype holds up on the wrist."
        )
        punch = "In watches, the first drop is just the warm-up—how it wears six months later is what counts."
        headline = short_title[:68]
    else:
        chosen = random.choice(NORMIE_EPISODES)
        hook = chosen["hook"]
        series_line = chosen["series_line"].format(ep=ep_num)
        body = chosen["body"]
        punch = chosen["punch"]
        headline = f"EP. {ep_num}  •  WATCHES FOR NORMIES"

    lines = [hook, series_line, body, punch]
    print(f"[1/5] Built Episode {ep_num} ({'SCENE' if scene_mode else 'NORMIE'}): {headline}", flush=True)
    return {
        "ep_num": ep_num,
        "headline": headline,
        "lines": lines,
        "photos": photos,
    }


async def _tts_stream(text, mp3_path, voice):
    comm = edge_tts.Communicate(text, voice, rate="+2%", pitch="+0Hz", volume="+5%")
    timings = []
    with open(mp3_path, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 10_000_000.0
                d = chunk["duration"] / 10_000_000.0
                timings.append({"word": chunk["text"], "start": s, "end": s + max(d, 0.11)})
    return timings


def build_voiceover(story, mp3_path="voice.mp3"):
    print(f"[2/5] Generating voiceover ({VOICE_NAME})...", flush=True)
    spoken = "  ".join(story["lines"])
    try:
        timings = asyncio.run(_tts_stream(spoken, mp3_path, VOICE_NAME))
    except Exception as exc:
        print(f"      -> Fallback voice ({exc})", flush=True)
        timings = asyncio.run(_tts_stream(spoken, mp3_path, "en-US-GuyNeural"))

    if not os.path.isfile(mp3_path) or os.path.getsize(mp3_path) < 2000:
        raise RuntimeError("Edge TTS failed to generate valid audio.")

    if not timings:
        words = spoken.split()
        est = max(14.0, len(words) * 0.32)
        step = est / max(len(words), 1)
        timings = [{"word": w, "start": i * step, "end": (i + 1) * step} for i, w in enumerate(words)]

    return spoken, timings


def build_music_bed(wav_path="music.wav", duration_sec=22.0):
    sr = 44100
    total = int(sr * duration_sec)
    chords = [
        (130.81, 196.00, 246.94, 329.63),
        (146.83, 220.00, 261.63, 329.63),
        (164.81, 246.94, 293.66, 392.00),
        (174.61, 220.00, 261.63, 349.23),
    ]
    with wave.open(wav_path, "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        chunk = 4410
        for s in range(0, total, chunk):
            e = min(s + chunk, total)
            buf = bytearray()
            for n in range(s, e):
                t = n / sr
                env = min(1.0, t / 1.2) * min(1.0, max(0.0, (duration_sec - t) / 1.5))
                chord = chords[int(t / 3.8) % len(chords)]
                val = 0.0
                for idx, f in enumerate(chord):
                    val += math.sin(2.0 * math.pi * f * t + idx * 0.35) / (idx + 1.3)
                sample = int(max(-32767, min(32767, val * env * 1050)))
                buf.extend(struct.pack("<h", sample))
            wf.writeframes(buf)


def get_duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path]
    ).decode("utf-8").strip()
    return float(out)


def load_font(size, bold=True):
    paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
    ]
    for p in paths:
        if os.path.isfile(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def pan_across_photo(photo, box_w, box_h, t, total_dur, pan_dir=1):
    overscan_w = int(box_w * 1.42)
    overscan_h = int(box_h * 1.28)
    big = ImageOps.fit(photo, (overscan_w, overscan_h), method=Image.Resampling.LANCZOS)
    max_dx = max(0, overscan_w - box_w)
    max_dy = max(0, overscan_h - box_h)
    u = (t / max(total_dur, 0.1)) % 1.0
    if pan_dir < 0:
        u = 1.0 - u
    left = int(max_dx * u)
    top = int((max_dy * 0.5) + math.sin(u * math.pi * 2.0) * (max_dy * 0.35))
    top = max(0, min(max_dy, top))
    return big.crop((left, top, left + box_w, top + box_h))


def render_clean_reel(story, timings, voice_mp3="voice.mp3", out_mp4="reel.mp4"):
    print("[3/5] Rendering clean banner-free motion Reel...", flush=True)
    voice_dur = get_duration(voice_mp3)
    total_dur = max(15.0, min(26.0, voice_dur + 1.2))
    total_frames = int(total_dur * FPS)

    music_wav = "music.wav"
    build_music_bed(music_wav, total_dur)

    photos = story.get("photos") or []

    chunks = []
    for i in range(0, len(timings), 4):
        grp = timings[i : i + 4]
        chunks.append({"words": grp, "start": grp[0]["start"], "end": grp[-1]["end"] + 0.12})

    bg_light = (247, 245, 240)
    card_bg = (255, 255, 255)
    ink_dark = (18, 20, 24)
    gold_rule = (176, 136, 54)

    font_headline = load_font(46, True)
    font_caption = load_font(48, True)

    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS),
        "-i", "-",
        "-i", voice_mp3,
        "-i", music_wav,
        "-filter_complex",
        "[1:a]volume=1.38[v];[2:a]volume=0.24[m];[v][m]amix=inputs=2:duration=first:dropout_transition=2[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
        "-t", f"{total_dur:.2f}",
        out_mp4,
    ]

    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    for idx in range(total_frames):
        t = idx / FPS
        prog = t / total_dur

        frame = Image.new("RGB", (WIDTH, HEIGHT), bg_light)
        draw = ImageDraw.Draw(frame)

        # Thin progress line only (no top banner)
        draw.rectangle((0, 0, int(prog * WIDTH), 6), fill=ink_dark)

        # Hook / episode headline
        hl_words = story["headline"].split()
        hl_lines, cur = [], ""
        for w in hl_words:
            test = f"{cur} {w}".strip()
            if len(test) <= 30:
                cur = test
            else:
                hl_lines.append(cur)
                cur = w
        if cur:
            hl_lines.append(cur)

        hy = 165
        for line in hl_lines[:2]:
            draw.text((72, hy), line, fill=ink_dark, font=font_headline, anchor="lm")
            hy += 58
        draw.rectangle((72, hy + 8, 210, hy + 14), fill=gold_rule)

        # Continuous motion visual frame
        box_w, box_h = WIDTH - 144, 760
        box_y = hy + 42
        if photos:
            p_idx = int(prog * len(photos)) % len(photos)
            direction = 1 if p_idx % 2 == 0 else -1
            panned = pan_across_photo(photos[p_idx], box_w, box_h, t, total_dur, pan_dir=direction)
            frame.paste(panned, (72, box_y))
        else:
            strip_w = box_w * 2
            strip = Image.new("RGB", (strip_w, box_h), (235, 232, 225))
            sdraw = ImageDraw.Draw(strip)
            for gx in range(180, strip_w, 360):
                sdraw.ellipse((gx - 150, box_h // 2 - 150, gx + 150, box_h // 2 + 150), outline=(45, 48, 56), width=6)
                ang = math.radians(t * 75.0 + gx)
                sdraw.line((gx, box_h // 2, gx + 120 * math.cos(ang), box_h // 2 + 120 * math.sin(ang)), fill=gold_rule, width=5)
            scroll_x = int(((t * 150.0) % (strip_w - box_w)))
            frame.paste(strip.crop((scroll_x, 0, scroll_x + box_w, box_h)), (72, box_y))

        draw.rectangle((72, box_y, 72 + box_w, box_y + box_h), outline=(212, 207, 197), width=3)

        # Synced captions
        active = next((c for c in chunks if c["start"] <= t <= c["end"]), None)
        if active:
            cap_text = " ".join(w["word"] for w in active["words"])
            cap_words = cap_text.split()
            c_lines, c_cur = [], ""
            for w in cap_words:
                test = f"{c_cur} {w}".strip()
                if len(test) <= 25:
                    c_cur = test
                else:
                    c_lines.append(c_cur)
                    c_cur = w
            if c_cur:
                c_lines.append(c_cur)

            cy_start = 1510
            for i_line, line_str in enumerate(c_lines[:3]):
                bbox = draw.textbbox((0, 0), line_str, font=font_caption)
                tw = bbox[2] - bbox[0]
                th = bbox[3] - bbox[1]
                lx = (WIDTH - tw) // 2
                ly = cy_start + i_line * 70
                draw.rounded_rectangle(
                    (lx - 20, ly - 10, lx + tw + 20, ly + th + 12),
                    radius=12,
                    fill=card_bg,
                    outline=(224, 220, 210),
                    width=2,
                )
                draw.text((lx, ly), line_str, fill=ink_dark, font=font_caption, anchor="lt")

        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    err = proc.stderr.read().decode("utf-8", errors="ignore")
    rc = proc.wait()
    if rc != 0 or not os.path.isfile(out_mp4) or os.path.getsize(out_mp4) < 10000:
        raise RuntimeError(f"FFmpeg render failed (rc={rc}): {err[-500:]}")

    print(f"      -> Rendered {out_mp4} ({os.path.getsize(out_mp4) / (1024 * 1024):.2f} MB, {total_dur:.1f}s)", flush=True)


def publish_reel_direct(video_path, caption):
    print("[4/5] Uploading directly to Meta via Resumable Upload...", flush=True)
    graph_host = "https://graph.instagram.com" if IG_TOKEN.startswith("IG") else "https://graph.facebook.com"
    graph_base = f"{graph_host}/{GRAPH_VERSION}"

    create_data = requests.post(
        f"{graph_base}/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
        timeout=45,
    ).json()
    if "error" in create_data or not create_data.get("id"):
        raise RuntimeError(f"Meta container failed: {create_data}")

    creation_id = create_data["id"]
    upload_uri = create_data.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{creation_id}"

    with open(video_path, "rb") as f:
        video_bytes = f.read()

    up_resp = requests.post(
        upload_uri,
        headers={
            "Authorization": f"OAuth {IG_TOKEN}",
            "offset": "0",
            "file_size": str(len(video_bytes)),
            "Content-Type": "application/octet-stream",
        },
        data=video_bytes,
        timeout=240,
    )
    if up_resp.status_code >= 400:
        raise RuntimeError(f"Meta upload failed (HTTP {up_resp.status_code}): {up_resp.text[:400]}")

    print("[5/5] Waiting for Instagram processing & publishing...", flush=True)
    status_url = f"{graph_base}/{creation_id}?fields=status_code,status&access_token={urllib.parse.quote(IG_TOKEN)}"
    deadline = time.time() + 300
    while time.time() < deadline:
        time.sleep(8)
        st_data = requests.get(status_url, timeout=30).json()
        if "error" in st_data:
            raise RuntimeError(f"Meta status error: {st_data}")
        code = st_data.get("status_code")
        print(f"      -> Status: {code}", flush=True)
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {st_data}")
    else:
        raise TimeoutError("Timed out waiting for Instagram video processing.")

    pub_data = requests.post(
        f"{graph_base}/{IG_USER_ID}/media_publish",
        data={"creation_id": creation_id, "access_token": IG_TOKEN},
        timeout=45,
    ).json()
    if "error" in pub_data or not pub_data.get("id"):
        raise RuntimeError(f"Meta publish failed: {pub_data}")

    print(f"SUCCESS! Published Reel ID: {pub_data['id']} to {HANDLE}", flush=True)


def main():
    require_secrets()
    ep_num = load_episode_number()
    story = build_episode_script(ep_num)
    _, timings = build_voiceover(story, "voice.mp3")
    render_clean_reel(story, timings, "voice.mp3", "reel.mp4")
    caption = (
        f"{story['lines'][0]}\n\n{story['lines'][1]} {story['lines'][2]} {story['lines'][3]}\n\n"
        f"{BRAND_NAME} ({HANDLE})\n#watches #horology #watchcollecting #luxurywatches"
    )
    publish_reel_direct("reel.mp4", caption)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FAILED: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
