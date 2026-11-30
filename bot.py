"""THE CHRONO ARCHIVE - zero-upload, AI-scripted watch explainer Reels."""
import asyncio
import io
import json
import os
import random
import re
import subprocess
import sys
import time
import urllib.parse
import wave

import edge_tts
import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v24.0").strip()
VOICE_NAME = os.environ.get("VOICE_NAME", "en-GB-RyanNeural").strip()
VOICE_RATE = os.environ.get("VOICE_RATE", "-2%").strip()
TOPIC = os.environ.get("TOPIC", "").strip()
GH_TOKEN = os.environ.get("GH_MODELS_TOKEN", "").strip()
PIXABAY_KEY = os.environ.get("PIXABAY_API_KEY", "").strip()
PRIMARY_MODEL = os.environ.get("MODEL", "openai/gpt-4o-mini").strip()
FALLBACK_MODELS = [
    PRIMARY_MODEL,
    "openai/gpt-4.1-mini",
    "meta/Llama-3.3-70B-Instruct",
]
DRY_RUN = os.environ.get("DRY_RUN", "").strip() == "1"

BRAND_NAME = "THE CHRONO ARCHIVE"
HANDLE = "@rajveersinghlamba1"
W, H = 1080, 1920
FPS = 30
STATE_FILE = "episode_state.json"
FFMPEG_LOG = "ffmpeg.log"
BEAT_PAD = 0.25
TAIL = 1.0
HASHTAGS = "#watches #horology #watchcollector #watchfacts #mechanicalwatch #watchnerd"

SYSTEM_PROMPT = """You write high-retention 25-35 second Instagram Reel scripts for The Chrono Archive.
Write like a sharp, calm watch nerd talking directly to a smart viewer.
Banned phrases: "most people miss", "at the end of the day", "game changer", "let's dive in", "without further ado", "hype".

Return ONLY valid JSON:
{
  "title": "short 3-6 word title",
  "tag": "WATCH SCENE" or "NORMIE DECODER",
  "beats": [
    {
      "say": "spoken narration for this beat",
      "query": "1-2 word stock search like watch, clock, gears, metal, time",
      "label": "1-3 UPPERCASE WORDS"
    }
  ],
  "caption": "2-3 sentence Instagram caption with a real takeaway"
}

Rules:
- 5 to 6 beats total.
- Beat 1 must open with a concrete surprise, rule, or myth-bust—never throat-clearing.
- Middle beats explain the actual mechanics, design choice, or history in plain, vivid English.
- Final beat lands a crisp payoff or lasting takeaway.
- Each "say" is 10-18 words so spoken pacing stays natural and punchy.
- Keep "query" to 1-2 simple words so Pixabay returns plenty of matching footage."""


def require_secrets():
    if DRY_RUN:
        return
    missing = [k for k, v in (("IG_USER_ID", IG_USER_ID), ("IG_TOKEN", IG_TOKEN)) if not v]
    if missing:
        raise RuntimeError("Missing GitHub Actions secrets: " + ", ".join(missing))


def next_episode_number():
    ep = 1
    if os.path.isfile(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                ep = int(json.load(f).get("episode", 0)) + 1
        except Exception:
            ep = 1
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"episode": ep}, f)
    except Exception:
        pass
    return ep


def get_duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path]
    ).decode().strip()
    return float(out)


def ease_inout(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3.0 - 2.0 * x)


def extract_json_object(text):
    if not text:
        return None
    s = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.I | re.M).strip()
    try:
        return json.loads(s)
    except Exception:
        a, b = s.find("{"), s.rfind("}")
        if a >= 0 and b > a:
            try:
                return json.loads(s[a:b + 1])
            except Exception:
                return None
    return None


def generate_script(topic):
    clean = re.sub(r"\s+", " ", topic or "mechanical watch movements").strip()
    fallback_beats = [
        {"say": f"A mechanical movement runs with zero battery—and {clean} proves why.",
         "query": "watch", "label": "ZERO BATTERY"},
        {"say": "Coiled spring power feeds a gear train that steps time forward steadily.",
         "query": "gears", "label": "GEAR TRAIN"},
        {"say": "Dial contrast and hand proportions keep readings instant at a glance.",
         "query": "clock", "label": "DIAL CLARITY"},
        {"say": "Hardened bearings and clean bevels cut friction across years of daily wear.",
         "query": "metal", "label": "LOW FRICTION"},
        {"say": "Real engineering outlasts trends because the physics stay honest.",
         "query": "time", "label": "LASTING VALUE"},
    ]
    default_ep = {
        "tag": "NORMIE DECODER",
        "title": clean[:65],
        "beats": fallback_beats,
        "caption": f"A closer look at {clean} on The Chrono Archive.",
    }
    if not GH_TOKEN:
        return default_ep

    hdr = {
        "Authorization": f"Bearer {GH_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
    }
    for m in FALLBACK_MODELS:
        if not m:
            continue
        try:
            r = requests.post(
                "https://models.github.ai/inference/chat/completions",
                headers=hdr,
                json={
                    "model": m,
                    "temperature": 0.75,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": f"TOPIC: {clean}"},
                    ],
                },
                timeout=40,
            )
            if r.status_code != 200:
                print(f"      -> [{m}] HTTP {r.status_code}", flush=True)
                continue
            parsed = extract_json_object(r.json()["choices"][0]["message"]["content"])
            if isinstance(parsed, dict) and isinstance(parsed.get("beats"), list) and len(parsed["beats"]) >= 4:
                beats = []
                for idx, b in enumerate(parsed["beats"][:6]):
                    say = re.sub(r"\s+", " ", str(b.get("say", ""))).strip()
                    q = re.sub(r"[^a-zA-Z0-9 ]+", " ", str(b.get("query", ""))).strip()[:30]
                    if not q:
                        q = fallback_beats[idx % len(fallback_beats)]["query"]
                    lbl = re.sub(r"\s+", " ", str(b.get("label", ""))).strip()[:24].upper()
                    if len(say) >= 10:
                        beats.append({"say": say, "query": q, "label": lbl})
                if len(beats) >= 4:
                    print(f"      -> scripted via [{m}]", flush=True)
                    return {
                        "tag": str(parsed.get("tag") or "NORMIE DECODER").upper()[:20],
                        "title": str(parsed.get("title") or clean)[:65],
                        "beats": beats,
                        "caption": str(parsed.get("caption") or default_ep["caption"])[:260],
                    }
        except Exception as exc:
            print(f"      -> [{m}] error: {exc}", flush=True)
    return default_ep


def fetch_pixabay_video(query, idx, used_ids):
    if not PIXABAY_KEY:
        return None
    words = [w for w in query.lower().split() if len(w) > 2]
    candidates = [query]
    if words:
        candidates.append(words[-1])
    candidates.extend(["watch", "clock", "gears", "metal"])

    seen = set()
    for q in candidates:
        if q in seen:
            continue
        seen.add(q)
        try:
            resp = requests.get(
                "https://pixabay.com/api/videos/",
                params={"key": PIXABAY_KEY, "q": q, "per_page": 10, "safesearch": "true"},
                timeout=15,
            )
            if resp.status_code != 200:
                continue
            hits = [h for h in (resp.json().get("hits") or []) if h.get("id") not in used_ids]
            random.shuffle(hits)
            for h in hits:
                vids = h.get("videos") or {}
                for tier in ("large", "medium", "small"):
                    info = vids.get(tier) or {}
                    url = info.get("url")
                    if url and (info.get("width") or 0) >= 640:
                        vr = requests.get(url, timeout=45)
                        if vr.status_code == 200 and len(vr.content) > 60000:
                            out_p = f"clip_{idx}.mp4"
                            with open(out_p, "wb") as f:
                                f.write(vr.content)
                            used_ids.add(h.get("id"))
                            return out_p
        except Exception:
            continue
    return None


def fetch_pixabay_photo(query, used_ids):
    if not PIXABAY_KEY:
        return None
    for q in (query, "watch", "clock", "gears"):
        try:
            resp = requests.get(
                "https://pixabay.com/api/",
                params={"key": PIXABAY_KEY, "q": q, "image_type": "photo", "per_page": 10, "safesearch": "true"},
                timeout=15,
            )
            if resp.status_code != 200:
                continue
            hits = [h for h in (resp.json().get("hits") or []) if h.get("id") not in used_ids]
            random.shuffle(hits)
            for h in hits:
                url = h.get("largeImageURL") or h.get("webformatURL")
                if not url:
                    continue
                ir = requests.get(url, timeout=25)
                if ir.status_code == 200 and len(ir.content) > 25000:
                    im = Image.open(io.BytesIO(ir.content)).convert("RGB")
                    if im.width >= 600 and im.height >= 400:
                        used_ids.add(h.get("id"))
                        return im
        except Exception:
            continue
    return None


def attach_visuals(episode):
    if not PIXABAY_KEY:
        print("      -> PIXABAY_API_KEY not set; using studio fallback cards", flush=True)
        return
    used_vids = set()
    used_imgs = set()
    v_count, p_count = 0, 0
    for i, b in enumerate(episode["beats"]):
        clip = fetch_pixabay_video(b["query"], i, used_vids)
        if clip:
            b["_clip"] = clip
            v_count += 1
            continue
        im = fetch_pixabay_photo(b["query"], used_imgs)
        if im is not None:
            b["_photo"] = im
            p_count += 1
    print(f"      -> Pixabay attached: {v_count} video clip(s), {p_count} photo(s)", flush=True)


async def _tts_one(text, path, voice):
    try:
        comm = edge_tts.Communicate(text, voice, rate=VOICE_RATE, boundary="WordBoundary")
    except TypeError:
        comm = edge_tts.Communicate(text, voice, rate=VOICE_RATE)
    words = []
    with open(path, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                s = chunk["offset"] / 10_000_000.0
                d = chunk["duration"] / 10_000_000.0
                words.append({"word": chunk["text"], "start": s, "end": s + max(d, 0.08)})
    return words


def synth_beat(text, path):
    for v in (VOICE_NAME, "en-GB-RyanNeural", "en-US-GuyNeural"):
        try:
            return asyncio.run(_tts_one(text, path, v))
        except Exception:
            continue
    raise RuntimeError("TTS failed across all voices.")


def even_timings(text, dur):
    words = text.split()
    weights = [len(w) + 2 for w in words]
    total = max(sum(weights), 1)
    out, t = [], 0.0
    for w, wt in zip(words, weights):
        step = dur * wt / total
        out.append({"word": w, "start": t, "end": t + step})
        t += step
    return out


def build_voice(episode, out_mp3="voice.mp3"):
    print(f"[2/4] Voicing {len(episode['beats'])} beats...", flush=True)
    paths, starts, durs, timings = [], [], [], []
    cursor = 0.0
    n = len(episode["beats"])
    for i, b in enumerate(episode["beats"]):
        text = b["say"]
        p = f"beat_{i}.mp3"
        words = synth_beat(text, p)
        d = get_duration(p)
        script_words = text.split()
        if words and len(words) == len(script_words):
            for w, sw in zip(words, script_words):
                w["word"] = sw
        elif not words or abs(words[-1]["end"] - d) > d:
            words = even_timings(text, d)
        pad = TAIL if i == n - 1 else BEAT_PAD
        paths.append(p)
        starts.append(cursor)
        durs.append(d + pad)
        timings.append([{"word": w["word"], "start": w["start"] + cursor, "end": w["end"] + cursor} for w in words])
        cursor += d + pad

    cmd = ["ffmpeg", "-y"]
    for p in paths:
        cmd += ["-i", p]
    parts, labels = [], []
    for i in range(n):
        pad = TAIL if i == n - 1 else BEAT_PAD
        parts.append(f"[{i}:a]apad=pad_dur={pad}[a{i}]")
        labels.append(f"[a{i}]")
    fc = ";".join(parts) + ";" + "".join(labels) + f"concat=n={n}:v=0:a=1[out]"
    cmd += ["-filter_complex", fc, "-map", "[out]", "-c:a", "libmp3lame", "-b:a", "192k", out_mp3]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return {"starts": starts, "durs": durs, "words": timings, "total": cursor}


def build_music(path, dur):
    sr = 44100
    n = int(sr * dur)
    t = np.arange(n) / sr
    chords = [(130.81, 196.00, 261.63, 329.63), (110.00, 164.81, 220.00, 329.63),
              (87.31, 130.81, 174.61, 261.63), (98.00, 146.83, 196.00, 293.66)]
    sig = np.zeros(n)
    seg = 6.0
    for k, chord in enumerate(chords * int(dur / (seg * 4) + 2)):
        a, b = k * seg, (k + 1) * seg
        if a >= dur:
            break
        m = (t >= a - 1.5) & (t < b + 1.5)
        env = np.clip((t[m] - (a - 1.5)) / 1.5, 0, 1) * np.clip(((b + 1.5) - t[m]) / 1.5, 0, 1)
        for j, f in enumerate(chord):
            sig[m] += env * np.sin(2 * np.pi * f * t[m] + j) * (0.45 / (j + 1))
    sig *= 0.20 * np.clip(t / 1.5, 0, 1) * np.clip((dur - t) / 1.5, 0, 1)
    with wave.open(path, "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes((np.clip(sig, -1, 1) * 30000).astype("<i2").tobytes())


def load_font(size):
    for p in ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
              "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"):
        if os.path.isfile(p):
            try:
                return ImageFont.truetype(p, int(size))
            except Exception:
                pass
    return ImageFont.load_default()


def open_clip(path, dur):
    return subprocess.Popen(
        ["ffmpeg", "-loglevel", "error", "-stream_loop", "-1", "-i", path, "-t", f"{dur + 0.6:.2f}",
         "-vf", f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS}",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    )


def read_clip_frame(proc):
    buf = proc.stdout.read(W * H * 3)
    if buf and len(buf) == W * H * 3:
        return Image.frombytes("RGB", (W, H), buf)
    return None


def prepare_photo_card(im):
    bg_small = ImageOps.fit(im, (W // 8, H // 8), method=Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(7))
    bg = bg_small.resize((W, H), Image.Resampling.BICUBIC)
    bg = Image.blend(bg, Image.new("RGB", (W, H), (14, 10, 6)), 0.50)

    card_w, card_h = 940, 820
    cx0 = (W - card_w) // 2
    cy0 = 365

    shadow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).rounded_rectangle(
        [cx0 - 8, cy0 + 18, cx0 + card_w + 8, cy0 + card_h + 26], radius=36, fill=(0, 0, 0, 155)
    )
    shadow = shadow.filter(ImageFilter.GaussianBlur(18))

    fg_big = ImageOps.fit(im, (int(card_w * 1.18), int(card_h * 1.18)), method=Image.Resampling.LANCZOS)
    return bg, shadow, fg_big, cx0, cy0, card_w, card_h


def render_photo_frame(beat, p, bi):
    if "_card" not in beat:
        im = beat.get("_photo")
        if im is None:
            im = Image.new("RGB", (1080, 960), (34, 24, 14))
        beat["_card"] = prepare_photo_card(im)

    bg, shadow, fg_big, cx0, cy0, card_w, card_h = beat["_card"]
    e = ease_inout(p)
    zoom = (1.02 + 0.10 * e) if (bi % 2 == 0) else (1.12 - 0.10 * e)
    pan_x = (e - 0.5) * 32.0 if (bi % 2 == 0) else (0.5 - e) * 32.0

    cw = int(fg_big.width / (1.18 * zoom))
    ch = int(fg_big.height / (1.18 * zoom))
    ox = max(0, min(fg_big.width - cw, int((fg_big.width - cw) * 0.5 + pan_x)))
    oy = max(0, min(fg_big.height - ch, int((fg_big.height - ch) * 0.5)))
    cropped = fg_big.crop((ox, oy, ox + cw, oy + ch)).resize((card_w, card_h), Image.Resampling.BILINEAR)

    card_rgba = cropped.convert("RGBA")
    mask = Image.new("L", (card_w, card_h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, card_w - 1, card_h - 1], radius=32, fill=255)
    card_rgba.putalpha(mask)

    frame = bg.convert("RGBA")
    frame.alpha_composite(shadow)
    frame.alpha_composite(card_rgba, (cx0, cy0))

    draw = ImageDraw.Draw(frame)
    draw.rounded_rectangle([cx0, cy0, cx0 + card_w, cy0 + card_h], radius=32, outline=(224, 178, 92, 230), width=3)
    return frame.convert("RGB")


def make_chunks(words):
    chunks, cur, chars = [], [], 0
    for w in words:
        if cur and (len(cur) >= 4 or chars + len(w["word"]) > 22):
            chunks.append(cur)
            cur, chars = [], 0
        cur.append(w)
        chars += len(w["word"]) + 1
        if w["word"].endswith((".", "?", "!")):
            chunks.append(cur)
            cur, chars = [], 0
    if cur:
        chunks.append(cur)
    return [{"words": c, "start": c[0]["start"], "end": c[-1]["end"] + 0.14} for c in chunks]


def draw_caption(draw, chunk, t):
    words = [w["word"] for w in chunk]
    cur = max((i for i, w in enumerate(chunk) if w["start"] <= t), default=0)
    size = 64
    while size > 40:
        f = load_font(size)
        total = sum(f.getlength(w + " ") for w in words) - f.getlength(" ")
        if total <= 900:
            break
        size -= 4
    f = load_font(size)
    total = sum(f.getlength(w + " ") for w in words) - f.getlength(" ")
    x = W / 2 - total / 2
    y = 1490
    for i, w in enumerate(words):
        col = (240, 196, 98) if i == cur else (252, 247, 238)
        draw.text((x, y), w, font=f, fill=col, anchor="lm", stroke_width=6, stroke_fill=(12, 8, 4))
        x += f.getlength(w + " ")


def render_reel(episode, ep_num, vo, out_mp4="reel.mp4"):
    print("[3/4] Rendering Reel...", flush=True)
    total = max(8.0, float(vo["total"]))
    total_frames = int(total * FPS)
    beats = episode["beats"]
    all_words = [w for ws in vo["words"] for w in ws]
    chunks = make_chunks(all_words)
    last_word_end = all_words[-1]["end"] if all_words else total

    music_wav = "music.wav"
    build_music(music_wav, total)
    fallback_bg = Image.new("RGB", (W, H), (22, 15, 9))
    badge = f"EP. {ep_num}  |  {episode['tag']}"

    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
        "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
        "-i", "voice.mp3", "-i", music_wav,
        "-filter_complex",
        "[1:a]volume=1.35[v];[2:a]volume=0.22[m];[v][m]amix=inputs=2:duration=first:dropout_transition=2[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
        "-t", f"{total:.2f}", out_mp4,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=open(FFMPEG_LOG, "w"))

    bi = 0
    reader, reader_bi, last_img = None, -1, None
    for idx in range(total_frames):
        t = idx / FPS
        while bi < len(beats) - 1 and t >= vo["starts"][bi + 1]:
            bi += 1
        beat = beats[bi]
        lt = t - vo["starts"][bi]
        dur = vo["durs"][bi]
        p = min(1.0, max(0.0, lt / max(dur, 0.1)))

        if beat.get("_clip"):
            if reader_bi != bi:
                if reader:
                    reader.kill()
                reader, reader_bi, last_img = open_clip(beat["_clip"], dur), bi, None
            clip_img = read_clip_frame(reader) or last_img or fallback_bg
            last_img = clip_img
            zoom = (1.0 + 0.08 * p) if (bi % 2 == 0) else (1.08 - 0.08 * p)
            zw, zh = int(W * zoom), int(H * zoom)
            zoomed = clip_img.resize((zw, zh), Image.Resampling.BILINEAR).crop(
                ((zw - W) // 2, (zh - H) // 2, (zw - W) // 2 + W, (zh - H) // 2 + H)
            )
            frame = Image.blend(zoomed, Image.new("RGB", (W, H), (12, 8, 4)), 0.18)
        else:
            frame = render_photo_frame(beat, p, bi)

        draw = ImageDraw.Draw(frame)
        draw.text((W / 2, 185), badge, font=load_font(30), fill=(222, 176, 88), anchor="mm",
                  stroke_width=3, stroke_fill=(12, 8, 4))
        draw.text((W / 2, 250), episode["title"][:44], font=load_font(44), fill=(252, 247, 238), anchor="mm",
                  stroke_width=4, stroke_fill=(12, 8, 4))

        if beat.get("label"):
            draw.text((W / 2, 1255), beat["label"], font=load_font(34), fill=(246, 216, 144), anchor="mm",
                      stroke_width=3, stroke_fill=(12, 8, 4))

        if t <= last_word_end + 0.3:
            active = next((c for c in chunks if c["start"] - 0.02 <= t <= c["end"]), None)
            if active:
                draw_caption(draw, active["words"], t)
        else:
            k = min(1.0, (t - last_word_end - 0.3) / 0.5)
            c1 = tuple(int(v * k) for v in (240, 196, 98))
            c2 = tuple(int(v * k) for v in (230, 222, 206))
            draw.text((W / 2, 1440), BRAND_NAME, font=load_font(56), fill=c1, anchor="mm",
                      stroke_width=5, stroke_fill=(12, 8, 4))
            draw.text((W / 2, 1520), f"Follow for Episode {ep_num + 1}", font=load_font(36), fill=c2, anchor="mm",
                      stroke_width=4, stroke_fill=(12, 8, 4))

        proc.stdin.write(frame.tobytes())

    if reader:
        reader.kill()
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0 or not os.path.isfile(out_mp4) or os.path.getsize(out_mp4) < 10000:
        raise RuntimeError(f"FFmpeg render failed (rc={rc})")
    print(f"      -> Rendered {out_mp4} ({os.path.getsize(out_mp4) / (1024 * 1024):.2f} MB, {total:.1f}s)", flush=True)


def publish_reel_direct(video_path, caption):
    print("[4/4] Uploading directly to Meta via Resumable Upload...", flush=True)
    graph_host = "https://graph.instagram.com" if IG_TOKEN.startswith("IG") else "https://graph.facebook.com"
    graph_base = f"{graph_host}/{GRAPH_VERSION}"

    create_data = requests.post(
        f"{graph_base}/{IG_USER_ID}/media",
        data={"media_type": "REELS", "upload_type": "resumable", "caption": caption,
              "share_to_feed": "true", "access_token": IG_TOKEN},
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
        headers={"Authorization": f"OAuth {IG_TOKEN}", "offset": "0",
                 "file_size": str(len(video_bytes)), "Content-Type": "application/octet-stream"},
        data=video_bytes,
        timeout=240,
    )
    if up_resp.status_code >= 400:
        raise RuntimeError(f"Meta upload failed (HTTP {up_resp.status_code}): {up_resp.text[:400]}")

    status_url = f"{graph_base}/{creation_id}?fields=status_code,status&access_token={urllib.parse.quote(IG_TOKEN)}"
    deadline = time.time() + 300
    while time.time() < deadline:
        time.sleep(8)
        st_data = requests.get(status_url, timeout=30).json()
        if "error" in st_data:
            raise RuntimeError(f"Meta status error: {st_data}")
        code = st_data.get("status_code")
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
    ep_num = next_episode_number()
    episode = generate_script(TOPIC)
    print(f"[1/4] Episode {ep_num}: {episode['title']}", flush=True)
    attach_visuals(episode)
    vo = build_voice(episode, "voice.mp3")
    render_reel(episode, ep_num, vo, "reel.mp4")

    if DRY_RUN:
        print("DRY RUN: skipping Instagram upload.", flush=True)
        return

    hook = episode["beats"][0]["say"]
    extra = episode.get("caption") or f"Episode {ep_num}: {episode['title']}. One watch explainer at a time."
    caption = f"{hook}\n\n{extra}\n\n{BRAND_NAME} ({HANDLE})\n{HASHTAGS}"
    publish_reel_direct("reel.mp4", caption)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FAILED: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
