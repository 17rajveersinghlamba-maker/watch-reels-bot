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
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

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

NORMIE_EXPLAINERS = [
    {
        "title": "THE 18,000-BEAT HEARTBEAT",
        "hook": "A mechanical watch has zero battery—yet a tiny wheel inside swings eighteen thousand times every single hour.",
        "series": "Episode {ep} of explaining watch stuff to normies without the snobby jargon.",
        "explain": "That balance wheel acts like a high-speed pendulum. Every swing lets gears release energy one micro-step at a time using nothing but a wound mainspring.",
        "payoff": "No software, no charging cable—just spring tension and metal keeping time.",
    },
    {
        "title": "WHY DIVE BEZELS LOCK ONE WAY",
        "hook": "Touch a real dive watch bezel and it refuses to turn clockwise—and that one rule can save a diver's life.",
        "series": "Episode {ep} of breaking down watch mechanics for normal people.",
        "explain": "Divers line the bezel up with the minute hand to track time underwater. A one-way spring means a bump can only shorten remaining time—never fake extra air.",
        "payoff": "Smart engineering exists so a mistake never lies to you underwater.",
    },
    {
        "title": "REAL RUBIES INSIDE WATCHES",
        "hook": "The red stones inside a luxury watch aren't there to look flashy—they're microscopic friction armor.",
        "series": "Episode {ep} of teaching you what's actually going on in the watch world.",
        "explain": "Tiny steel gear pivots spin thousands of times an hour. Synthetic corundum rubies are ultra-hard and smooth, holding a microscopic drop of oil so parts don't grind down.",
        "payoff": "Those tiny rubies are why mechanical movements can last for generations.",
    },
    {
        "title": "WHY WATCHES READ 10:10",
        "hook": "Almost every watch ad on earth parks the hands at ten past ten—and it's a pure visual trick.",
        "series": "Episode {ep} of decoding what's happening in watch culture for everyday people.",
        "explain": "At other hours, the hands block the logo, sub-dials, or date window. Ten-ten frames the brand name cleanly and opens up the dial like a smile.",
        "payoff": "Once you notice it, you see that framing trick on every single billboard.",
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


def fetch_media_and_news():
    clip_path = None
    if PEXELS_API_KEY:
        try:
            q = random.choice(["luxury watch macro", "gold watch wrist", "mechanical watch gears"])
            r = requests.get(
                "https://api.pexels.com/videos/search",
                headers={"Authorization": PEXELS_API_KEY},
                params={"query": q, "per_page": 6, "orientation": "portrait"},
                timeout=12,
            )
            if r.status_code == 200:
                videos = r.json().get("videos") or []
                random.shuffle(videos)
                for vid in videos:
                    for vf in vid.get("video_files") or []:
                        link = vf.get("link")
                        if link and vf.get("file_type") == "video/mp4" and (vf.get("width") or 0) >= 720:
                            vr = requests.get(link, timeout=25)
                            if vr.status_code == 200 and len(vr.content) > 100000:
                                clip_path = "stock_watch.mp4"
                                with open(clip_path, "wb") as f:
                                    f.write(vr.content)
                                break
                    if clip_path:
                        break
        except Exception:
            clip_path = None

    articles = []
    photo_candidates = []
    feeds = list(RSS_FEEDS)
    random.shuffle(feeds)

    for feed_url in feeds:
        try:
            resp = requests.get(
                feed_url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; ChronoArchiveBot/6.0)"},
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
                    articles.append((title, desc))
                    if img_url:
                        photo_candidates.append(img_url)
        except Exception:
            continue

    photos = []
    random.shuffle(photo_candidates)
    for url in photo_candidates:
        try:
            ir = requests.get(
                url,
                headers={"User-Agent": "Mozilla/5.0 (compatible; ChronoArchiveBot/6.0)"},
                timeout=10,
            )
            if ir.status_code == 200 and len(ir.content) > 15000:
                im = Image.open(io.BytesIO(ir.content)).convert("RGB")
                if im.width >= 400 and im.height >= 280:
                    photos.append(im)
                    if len(photos) >= 3:
                        break
        except Exception:
            continue

    return articles, photos, clip_path


def build_explainer_episode(ep_num):
    articles, photos, clip_path = fetch_media_and_news()
    scene_mode = (ep_num % 2 == 1) and bool(articles)

    if scene_mode:
        title, desc = articles[0]
        clean_title = re.sub(r"\s+", " ", title).strip()[:72]
        clean_desc = re.sub(r"\s+", " ", desc).strip()[:130].rsplit(" ", 1)[0] if len(desc) > 45 else ""
        hook = f"Nobody expected this move in watches—{clean_title} just got the whole scene talking."
        series = f"Episode {ep_num} of breaking down what's happening in the watch scene right now."
        explain = (
            f"{clean_desc}."
            if clean_desc
            else "Collectors are looking past the hype to check case proportions, dial legibility, and what's actually driving the movement."
        )
        payoff = "A bold release is only half the story—how it wears on real wrists decides if it lasts."
        overlay_title = clean_title.upper()[:46]
    else:
        item = random.choice(NORMIE_EXPLAINERS)
        hook = item["hook"]
        series = item["series"].format(ep=ep_num)
        explain = item["explain"]
        payoff = item["payoff"]
        overlay_title = f"EP. {ep_num}  •  {item['title']}"

    lines = [hook, series, explain, payoff]
    print(f"[1/5] Episode {ep_num} ({'SCENE' if scene_mode else 'NORMIE'}): {overlay_title}", flush=True)
    return {
        "ep_num": ep_num,
        "overlay_title": overlay_title,
        "lines": lines,
        "photos": photos,
        "clip_path": clip_path,
    }


async def _tts_stream(text, mp3_path, voice):
    comm = edge_tts.Communicate(text, voice, rate="+5%", pitch="+0Hz", volume="+6%")
    timings = []
    with open(mp3_path, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 10_000_000.0
                d = chunk["duration"] / 10_000_000.0
                timings.append({"word": chunk["text"], "start": s, "end": s + max(d, 0.10)})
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
        est = max(14.0, len(words) * 0.30)
        step = est / max(len(words), 1)
        timings = [{"word": w, "start": i * step, "end": (i + 1) * step} for i, w in enumerate(words)]

    return spoken, timings


def build_warm_music_bed(wav_path="music.wav", duration_sec=22.0):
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
                env = min(1.0, t / 1.0) * min(1.0, max(0.0, (duration_sec - t) / 1.4))
                chord = chords[int(t / 3.6) % len(chords)]
                val = 0.0
                for idx, f in enumerate(chord):
                    val += math.sin(2.0 * math.pi * f * t + idx * 0.35) / (idx + 1.3)
                sample = int(max(-32767, min(32767, val * env * 1100)))
                buf.extend(struct.pack("<h", sample))
            wf.writeframes(buf)


def get_duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", path]
    ).decode("utf-8").strip()
    return float(out)


def load_font(size, bold=True):
    paths = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ]
    for p in paths:
        if os.path.isfile(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def extract_clip_frames(clip_path, total_frames):
    raw_path = "clip_raw.rgb"
    cmd = [
        "ffmpeg", "-y", "-stream_loop", "-1", "-i", clip_path,
        "-vf", f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase,crop={WIDTH}:{HEIGHT},fps={FPS}",
        "-frames:v", str(total_frames),
        "-f", "rawvideo", "-pix_fmt", "rgb24", raw_path,
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    frame_bytes = WIDTH * HEIGHT * 3
    frames = []
    if os.path.isfile(raw_path):
        with open(raw_path, "rb") as f:
            while len(frames) < total_frames:
                chunk = f.read(frame_bytes)
                if len(chunk) < frame_bytes:
                    break
                frames.append(Image.frombytes("RGB", (WIDTH, HEIGHT), chunk))
    return frames


def full_bleed_motion_bg(photo, t, total_dur, zoom_start=1.15, zoom_end=1.42):
    """Full-bleed 1080x1920 warm motion canvas with continuous zoom + pan."""
    u = min(1.0, max(0.0, t / max(total_dur, 0.1)))
    zoom = zoom_start + (zoom_end - zoom_start) * u
    zw = int(WIDTH * zoom)
    zh = int(HEIGHT * zoom)
    fitted = ImageOps.fit(photo, (zw, zh), method=Image.Resampling.LANCZOS)
    max_dx = max(0, zw - WIDTH)
    max_dy = max(0, zh - HEIGHT)
    left = int(max_dx * (0.25 + 0.5 * u))
    top = int(max_dy * (0.30 + 0.4 * math.sin(u * math.pi)))
    left = max(0, min(max_dx, left))
    top = max(0, min(max_dy, top))
    crop = fitted.crop((left, top, left + WIDTH, top + HEIGHT))
    # Warm golden-amber tint & soft vignette so white text pops cleanly like Goldammer
    warm_overlay = Image.new("RGB", (WIDTH, HEIGHT), (42, 28, 14))
    blended = Image.blend(crop, warm_overlay, 0.22)
    return blended


def warm_fallback_motion_bg(t, total_dur):
    """Full-bleed warm amber-espresso motion background when no external photo is returned."""
    img = Image.new("RGB", (WIDTH, HEIGHT), (32, 22, 14))
    draw = ImageDraw.Draw(img)
    shift_x = int(math.sin(t * 0.7) * 140)
    shift_y = int(math.cos(t * 0.5) * 120)
    draw.ellipse((140 + shift_x, 420 + shift_y, 940 + shift_x, 1220 + shift_y), fill=(68, 46, 24))
    draw.ellipse((270 - shift_x // 2, 550 - shift_y // 2, 810 - shift_x // 2, 1090 - shift_y // 2), outline=(196, 154, 78), width=4)
    return img.filter(ImageFilter.GaussianBlur(radius=18))


def render_goldammer_explainer(story, timings, voice_mp3="voice.mp3", out_mp4="reel.mp4"):
    print("[3/5] Rendering full-bleed warm explainer Reel...", flush=True)
    voice_dur = get_duration(voice_mp3)
    total_dur = max(15.0, min(26.0, voice_dur + 1.0))
    total_frames = int(total_dur * FPS)

    music_wav = "music.wav"
    build_warm_music_bed(music_wav, total_dur)

    clip_frames = extract_clip_frames(story["clip_path"], total_frames) if story.get("clip_path") else []
    photos = story.get("photos") or []

    chunks = []
    for i in range(0, len(timings), 4):
        grp = timings[i : i + 4]
        chunks.append({"words": grp, "start": grp[0]["start"], "end": grp[-1]["end"] + 0.12})

    font_top = load_font(38, True)
    font_cap = load_font(50, True)
    cream = (252, 248, 240)
    gold = (232, 186, 92)
    shadow = (14, 10, 6)

    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24", "-s", f"{WIDTH}x{HEIGHT}", "-r", str(FPS),
        "-i", "-",
        "-i", voice_mp3,
        "-i", music_wav,
        "-filter_complex",
        "[1:a]volume=1.40[v];[2:a]volume=0.25[m];[v][m]amix=inputs=2:duration=first:dropout_transition=2[aout]",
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

        if idx < len(clip_frames):
            frame = clip_frames[idx].copy()
        elif photos:
            p_idx = int(prog * len(photos)) % len(photos)
            z0 = 1.12 if p_idx % 2 == 0 else 1.38
            z1 = 1.40 if p_idx % 2 == 0 else 1.12
            frame = full_bleed_motion_bg(photos[p_idx], t, total_dur, zoom_start=z0, zoom_end=z1)
        else:
            frame = warm_fallback_motion_bg(t, total_dur)

        draw = ImageDraw.Draw(frame)

        # Subtle top & bottom dark gradients so text stays crisp without boxes or empty margins
        for y in range(260):
            alpha = int(155 * (1.0 - y / 260.0))
            draw.line((0, y, WIDTH, y), fill=(shadow[0], shadow[1], shadow[2])) if alpha > 90 else None
        draw.rectangle((0, 0, WIDTH, 230), fill=(18, 13, 8))
        draw.rectangle((0, HEIGHT - 420, WIDTH, HEIGHT), fill=(18, 13, 8))

        # Minimal top title (Goldammer-style clean placement, no banner bar)
        draw.text((WIDTH // 2 + 2, 122), story["overlay_title"], fill=shadow, font=font_top, anchor="mm")
        draw.text((WIDTH // 2, 120), story["overlay_title"], fill=cream, font=font_top, anchor="mm")

        # Synced bottom captions
        active = next((c for c in chunks if c["start"] <= t <= c["end"]), None)
        if active:
            cap_text = " ".join(w["word"] for w in active["words"])
            words = cap_text.split()
            lines, cur = [], ""
            for w in words:
                test = f"{cur} {w}".strip()
                if len(test) <= 24:
                    cur = test
                else:
                    lines.append(cur)
                    cur = w
            if cur:
                lines.append(cur)

            y0 = HEIGHT - 310
            for i_l, ln in enumerate(lines[:3]):
                yy = y0 + i_l * 68
                draw.text((WIDTH // 2 + 3, yy + 3), ln, fill=shadow, font=font_cap, anchor="mm")
                draw.text((WIDTH // 2, yy), ln, fill=cream if i_l < len(lines) - 1 else gold, font=font_cap, anchor="mm")

        # Hairline progress rule at bottom edge
        draw.rectangle((0, HEIGHT - 8, int(prog * WIDTH), HEIGHT), fill=gold)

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
    story = build_explainer_episode(ep_num)
    _, timings = build_voiceover(story, "voice.mp3")
    render_goldammer_explainer(story, timings, "voice.mp3", "reel.mp4")
    caption = (
        f"{story['lines'][0]}\n\n{story['lines'][1]} {story['lines'][2]} {story['lines'][3]}\n\n"
        f"{BRAND_NAME} ({HANDLE})\n#watches #horology #watchcollector #luxurywatches"
    )
    publish_reel_direct("reel.mp4", caption)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FAILED: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
