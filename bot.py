"""THE CHRONO ARCHIVE — CINEMATIC REELS BOT"""
import asyncio
import io
import json
import os
import random
import re
import subprocess
import sys
import time

import edge_tts
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps

IG_ID = os.getenv("IG_USER_ID", "").strip()
TOKEN = os.getenv("IG_TOKEN", "").strip()
PIXABAY = os.getenv("PIXABAY_API_KEY", "").strip()
GH_TOKEN = os.getenv("GH_MODELS_TOKEN", "").strip()
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()
TOPIC = os.getenv("TOPIC", "").strip()
VERSION = os.getenv("GRAPH_VERSION", "v24.0").strip()
VOICE = os.getenv("VOICE_NAME", "en-GB-RyanNeural").strip()
RATE = os.getenv("VOICE_RATE", "+8%").strip()
DRY_RUN = os.getenv("DRY_RUN", "").strip().lower() in ("1", "true", "yes")

W, H, FPS = 1080, 1920, 30
BRAND = "THE CHRONO ARCHIVE"
HANDLE = "@rajveersinghlamba1"
TAGS = "#watches #horology #watchcollector #watchfacts #mechanicalwatch"
API = "https://graph.facebook.com/" + VERSION

PROMPT = """Create an original Instagram Reel script about watches.
Make it 25-35 seconds. Be surprising, factual, punchy, conversational.
No generic intro. Hook immediately. 5 beats, each 10-18 spoken words.
Include a concrete fact, mechanics, story, or myth-bust. End with a memorable payoff.
Return ONLY JSON:
{"title":"short title","caption":"short useful caption",
"beats":[{"say":"spoken line","query":"Pixabay stock footage search phrase","label":"SHORT CAPTION"}]}
Use distinct stock queries like luxury watch macro, watchmaker, gears, wristwatch, movement.
Avoid repeated phrases and fake facts."""


def log(s):
    print(s, flush=True)


def run(cmd):
    subprocess.run(cmd, check=True)


def duration(path):
    return float(
        subprocess.check_output([
            "ffprobe", "-v", "error", "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1", path,
        ])
        .decode()
        .strip()
    )


def parse_json_loose(txt):
    txt = re.sub(r"```(?:json)?|```", "", txt or "").strip()
    a, b = txt.find("{"), txt.rfind("}")
    if a == -1 or b <= a:
        return None
    return json.loads(txt[a:b + 1])


def get_script():
    default = {
        "title": "The Secret Inside Your Watch",
        "caption": "The tiny details inside a mechanical watch are doing far more than you think.",
        "beats": [
            {"say": "A mechanical watch stores energy in a spring, not a battery.", "query": "watch movement macro", "label": "NO BATTERY"},
            {"say": "As that spring unwinds, it powers an entire chain of tiny gears.", "query": "watch gears closeup", "label": "GEAR TRAIN"},
            {"say": "The escapement releases energy in controlled pulses instead of all at once.", "query": "mechanical watch escapement", "label": "CONTROLLED ENERGY"},
            {"say": "That is why the ticking rhythm is actually a mechanical system regulating time.", "query": "watchmaker repairing watch", "label": "THE TICK"},
            {"say": "A tiny machine on your wrist can run for days using stored energy alone.", "query": "luxury watch wrist macro", "label": "NO ELECTRICITY"},
        ],
    }
    topic_str = TOPIC or "interesting watch facts"

    if GEMINI_KEY:
        try:
            r = requests.post(
                "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent",
                params={"key": GEMINI_KEY},
                json={
                    "contents": [{"parts": [{"text": PROMPT + "\nTopic: " + topic_str}]}],
                    "generationConfig": {"temperature": 0.85},
                },
                timeout=40,
            )
            if r.ok:
                txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                obj = parse_json_loose(txt)
                if obj and len(obj.get("beats", [])) >= 4:
                    log("Script generated via Gemini.")
                    return obj
            log(f"Gemini skipped/failed (HTTP {r.status_code}); trying GitHub Models.")
        except Exception as e:
            log(f"Gemini error: {e}")

    if GH_TOKEN:
        try:
            r = requests.post(
                "https://models.github.ai/inference/chat/completions",
                headers={
                    "Authorization": "Bearer " + GH_TOKEN,
                    "Content-Type": "application/json",
                },
                json={
                    "model": "openai/gpt-4o-mini",
                    "messages": [{"role": "user", "content": PROMPT + "\nTopic: " + topic_str}],
                },
                timeout=35,
            )
            if r.ok:
                txt = r.json()["choices"][0]["message"]["content"]
                obj = parse_json_loose(txt)
                if obj and len(obj.get("beats", [])) >= 4:
                    log("Script generated via GitHub Models.")
                    return obj
            log(f"GitHub Models failed (HTTP {r.status_code}); using fallback script.")
        except Exception as e:
            log(f"GitHub Models error: {e}")

    return default


def pix_video(query, n):
    if not PIXABAY:
        return None
    try:
        r = requests.get(
            "https://pixabay.com/api/videos/",
            params={"key": PIXABAY, "q": query, "per_page": 12, "safesearch": "true"},
            timeout=20,
        )
        if not r.ok:
            return None
        hits = r.json().get("hits", [])
        random.shuffle(hits)
        for hit in hits:
            vids = hit.get("videos", {})
            for size in ("large", "medium", "small"):
                u = vids.get(size, {}).get("url")
                if not u:
                    continue
                v = requests.get(u, timeout=60)
                if v.ok and len(v.content) > 50000:
                    path = f"pix_{n}.mp4"
                    with open(path, "wb") as f:
                        f.write(v.content)
                    return path
    except Exception as e:
        log("Pixabay video lookup: " + str(e))
    return None


def pix_photo(query, n):
    if not PIXABAY:
        return None
    try:
        r = requests.get(
            "https://pixabay.com/api/",
            params={
                "key": PIXABAY, "q": query, "image_type": "photo",
                "per_page": 12, "safesearch": "true",
            },
            timeout=20,
        )
        if not r.ok:
            return None
        hits = r.json().get("hits", [])
        random.shuffle(hits)
        for h in hits:
            u = h.get("largeImageURL") or h.get("webformatURL")
            if not u:
                continue
            p = requests.get(u, timeout=40)
            if p.ok and len(p.content) > 20000:
                im = Image.open(io.BytesIO(p.content)).convert("RGB")
                if im.width > 600:
                    return im
    except Exception as e:
        log("Pixabay photo lookup: " + str(e))
    return None


def attach_assets(ep):
    log(f"Searching Pixabay (key set: {bool(PIXABAY)})...")
    for i, b in enumerate(ep["beats"]):
        query = b.get("query") or "luxury watch macro"
        b["_clip"] = pix_video(query, i)
        if not b["_clip"]:
            b["_photo"] = pix_photo(query, i)
        if not b.get("_clip") and not b.get("_photo"):
            b["_photo"] = pix_photo("luxury watch", i)
        log(f"  Beat {i+1}: {'VIDEO' if b.get('_clip') else 'PHOTO' if b.get('_photo') else 'generated background'}")


async def tts(text, path):
    comm = edge_tts.Communicate(text, VOICE, rate=RATE)
    with open(path, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])


def make_voice(ep):
    files = []
    starts = []
    cursor = 0.0
    words_by_beat = []
    for i, b in enumerate(ep["beats"]):
        path = f"voice_{i}.mp3"
        log(f"Voice beat {i+1}/{len(ep['beats'])}")
        asyncio.run(tts(b["say"], path))
        d = duration(path)
        starts.append(cursor)
        files.append(path)
        words = b["say"].split()
        weights = [max(1, len(w)) for w in words]
        total = sum(weights)
        t = 0.0
        ww = []
        for word, weight in zip(words, weights):
            step = d * weight / total
            ww.append({"word": word, "start": cursor + t, "end": cursor + t + step})
            t += step
        words_by_beat.append(ww)
        cursor += d + (0.18 if i < len(ep["beats"]) - 1 else 0.4)
    cmd = ["ffmpeg", "-y"]
    for f in files:
        cmd += ["-i", f]
    inputs = []
    filters = []
    for i in range(len(files)):
        filters.append(f"[{i}:a]apad=pad_dur=0.18[a{i}]")
        inputs.append(f"[a{i}]")
    filters.append("".join(inputs) + f"concat=n={len(files)}:v=0:a=1[out]")
    cmd += ["-filter_complex", ";".join(filters), "-map", "[out]", "-c:a", "libmp3lame", "-b:a", "192k", "voice.mp3"]
    run(cmd)
    return {"starts": starts, "words": words_by_beat, "total": cursor}


def font(size):
    for p in [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf",
    ]:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def open_video(path):
    return subprocess.Popen(
        [
            "ffmpeg", "-loglevel", "error", "-stream_loop", "-1", "-i", path,
            "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}",
            "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )


def read_frame(p):
    data = p.stdout.read(W * H * 3)
    return Image.frombytes("RGB", (W, H), data) if len(data) == W * H * 3 else None


def photo_frame(im, t):
    if im is None:
        im = Image.new("RGB", (W, H), (18, 15, 12))
    zoom = 1.04 + 0.09 * (0.5 + 0.5 * np.sin(t * 0.6))
    iw, ih = int(W * zoom), int(H * zoom)
    im = ImageOps.fit(im, (iw, ih))
    return im.crop(((iw - W) // 2, (ih - H) // 2, (iw + W) // 2, (ih + H) // 2))


def caption_chunks(words):
    chunks = []
    cur = []
    for w in words:
        cur.append(w)
        if len(cur) >= 4 or w["word"].endswith((".", ",", "!", "?")):
            chunks.append(cur)
            cur = []
    if cur:
        chunks.append(cur)
    return chunks


def draw_words(draw, words, local_t, beat_start):
    if not words:
        return
    rel_ends = [w["end"] - beat_start for w in words]
    active = max(0, min(len(words) - 1, next((i for i, e in enumerate(rel_ends) if local_t <= e), len(words) - 1)))
    line_txt = " ".join(w["word"] for w in words)
    size = 64
    f = font(size)
    while f.getlength(line_txt) > 960 and size > 38:
        size -= 4
        f = font(size)
    widths = [f.getlength(w["word"] + " ") for w in words]
    x = (W - sum(widths)) / 2
    y = 1450
    for i, w in enumerate(words):
        color = (255, 198, 77) if i == active else (255, 255, 255)
        draw.text((x, y), w["word"], font=f, fill=color, anchor="lm", stroke_width=5, stroke_fill=(0, 0, 0))
        x += widths[i]


def render(ep, vo, output):
    total = vo["total"]
    cut = 1.45
    assets = [b.get("_clip") for b in ep["beats"]]
    photos = [b.get("_photo") for b in ep["beats"]]
    fallback = Image.new("RGB", (W, H), (18, 12, 8))
    cmd = [
        "ffmpeg", "-y", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}",
        "-r", str(FPS), "-i", "-", "-i", "voice.mp3",
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart",
        "-t", str(total), output,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    reader = None
    last = None
    current_seg = -1
    beat_index = 0
    chunks = [caption_chunks(ws) for ws in vo["words"]]
    nframes = int(total * FPS)
    for frame_i in range(nframes):
        t = frame_i / FPS
        while beat_index < len(ep["beats"]) - 1 and t >= vo["starts"][beat_index + 1]:
            beat_index += 1
        seg = int(t / cut)
        if seg != current_seg:
            if reader:
                reader.kill()
            current_seg = seg
            pick = seg % len(ep["beats"])
            reader = open_video(assets[pick]) if assets[pick] else None
            last = None
        if reader:
            img = read_frame(reader)
            if img is not None:
                last = img
        else:
            img = None
        if img is None:
            pick = seg % len(ep["beats"])
            img = photo_frame(photos[pick] or fallback, t)
        img = Image.blend(img, Image.new("RGB", (W, H), (0, 0, 0)), 0.24)
        d = ImageDraw.Draw(img)
        beat = ep["beats"][beat_index]
        d.text((W // 2, 170), BRAND, font=font(27), fill=(222, 180, 90), anchor="mm",
               stroke_width=2, stroke_fill=(0, 0, 0))
        d.text((W // 2, 1240), str(beat.get("label", "")).upper()[:28],
               font=font(38), fill=(235, 194, 112), anchor="mm",
               stroke_width=4, stroke_fill=(0, 0, 0))
        beat_start = vo["starts"][beat_index]
        local = t - beat_start
        active = next(
            (c for c in chunks[beat_index] if c and local <= (c[-1]["end"] - beat_start)),
            None,
        )
        if active:
            draw_words(d, active, local, beat_start)
        proc.stdin.write(img.tobytes())
    if reader:
        reader.kill()
    proc.stdin.close()
    if proc.wait() != 0 or not os.path.exists(output) or os.path.getsize(output) < 10000:
        raise RuntimeError("Video rendering failed. Check FFmpeg.")


def publish(video, caption):
    log("Creating Instagram Reel upload container...")
    r = requests.post(
        f"{API}/{IG_ID}/media",
        data={
            "media_type": "REELS", "upload_type": "resumable",
            "caption": caption, "share_to_feed": "true", "access_token": TOKEN,
        },
        timeout=60,
    )
    data = r.json()
    if not r.ok or not data.get("id"):
        raise RuntimeError(f"Container creation failed: {data}")
    cid = data["id"]
    uri = data.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{VERSION}/{cid}"
    size = os.path.getsize(video)
    log(f"Uploading {size / 1024 / 1024:.1f} MB video...")
    with open(video, "rb") as f:
        up = requests.post(
            uri,
            headers={
                "Authorization": "OAuth " + TOKEN, "offset": "0",
                "file_size": str(size), "Content-Type": "application/octet-stream",
            },
            data=f,
            timeout=300,
        )
    try:
        upload_data = up.json()
    except Exception:
        upload_data = {}
    if not up.ok or upload_data.get("success") is False:
        raise RuntimeError(f"Upload failed: HTTP {up.status_code} {up.text[:500]}")
    log("Waiting for Instagram processing...")
    end = time.time() + 300
    while time.time() < end:
        time.sleep(8)
        s = requests.get(
            f"{API}/{cid}",
            params={"fields": "status_code,status", "access_token": TOKEN},
            timeout=40,
        )
        sd = s.json()
        if not s.ok or "error" in sd:
            raise RuntimeError(f"Status check failed: {sd}")
        code = sd.get("status_code")
        log("Instagram processing status: " + str(code))
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Processing failed: {sd}")
    else:
        raise TimeoutError("Instagram processing timeout.")
    p = requests.post(
        f"{API}/{IG_ID}/media_publish",
        data={"creation_id": cid, "access_token": TOKEN},
        timeout=60,
    )
    pd = p.json()
    if not p.ok or not pd.get("id"):
        raise RuntimeError(f"Publish failed: {pd}")
    log("SUCCESS — published Reel ID " + str(pd["id"]))


def main():
    if not DRY_RUN and (not IG_ID or not TOKEN):
        raise RuntimeError("Missing IG_USER_ID or IG_TOKEN GitHub secret.")
    ep = get_script()
    log("SCRIPT: " + ep.get("title", "Watch story"))
    attach_assets(ep)
    vo = make_voice(ep)
    render(ep, vo, "reel.mp4")
    if DRY_RUN:
        log("DRY RUN finished. Reel generated; no Instagram post made.")
        return
    hook = ep["beats"][0]["say"]
    caption = f"{hook}\n\n{ep.get('caption', '')}\n\n{BRAND} {HANDLE}\n{TAGS}"
    publish("reel.mp4", caption)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log("FATAL ERROR: " + str(e))
        sys.exit(1)
