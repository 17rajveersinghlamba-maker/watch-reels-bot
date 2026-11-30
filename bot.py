"""THE CHRONO ARCHIVE - GitHub Models + Pixabay watch explainer Reels."""
import asyncio
import io
import json
import math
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
from PIL import Image, ImageDraw, ImageFont, ImageOps

IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v24.0").strip()
VOICE_NAME = os.environ.get("VOICE_NAME", "en-GB-RyanNeural").strip()
VOICE_RATE = os.environ.get("VOICE_RATE", "+0%").strip()
TOPIC = os.environ.get("TOPIC", "").strip()
GH_TOKEN = os.environ.get("GH_MODELS_TOKEN", "").strip()
PIXABAY_KEY = os.environ.get("PIXABAY_API_KEY", "").strip()
PRIMARY_MODEL = os.environ.get("MODEL", "openai/gpt-4o-mini").strip()
FALLBACK_MODELS = [
    PRIMARY_MODEL,
    "openai/gpt-4.1-mini",
    "meta/Llama-3.3-70B-Instruct",
]
DRY_RUN = os.environ.get("DRY_RUN", "").strip().lower() in ("1", "true", "yes")

BRAND_NAME = "THE CHRONO ARCHIVE"
HANDLE = "@rajveersinghlamba1"
W, H = 1080, 1920
FPS = 30
GW = 900
SS = 2
STATE_FILE = "episode_state.json"
FFMPEG_LOG = "ffmpeg.log"
BEAT_PAD = 0.25
TAIL = 1.0
HASHTAGS = "#watches #horology #watchcollector #watchfacts #mechanicalwatch #watchnerd"

VISUAL_TYPES = ("gears", "balance", "dial", "bezel", "jewel", "spring")

SYSTEM_PROMPT = """You write sharp, high-retention 25-35 second Instagram Reel scripts for The Chrono Archive.
Sound like a smart, calm watch enthusiast talking straight to a curious viewer. No fluff, no hype.
Banned phrases: "most people miss", "at the end of the day", "game changer", "let's dive in", "without further ado", "hype".

Return ONLY valid JSON:
{
  "title": "3-6 word punchy title",
  "tag": "WATCH SCENE" or "NORMIE DECODER",
  "beats": [
    {
      "say": "10-18 words spoken aloud",
      "query": "1-2 word stock search like watch, clock, gears, metal, time",
      "visual": "gears|balance|dial|bezel|jewel|spring",
      "label": "1-3 UPPERCASE WORDS"
    }
  ],
  "caption": "2-3 punchy sentences with a real takeaway"
}

Rules:
- 5 to 6 beats: concrete hook/myth-bust in beat 1, real watch mechanics or history in the middle, crisp payoff at the end.
- Keep "query" to 1-2 simple words so Pixabay returns plenty of matching clips/photos.
- Never repeat the same "visual" on consecutive beats."""


def require_secrets():
    print(
        f"[CONFIG] DRY_RUN={DRY_RUN} | IG_USER_ID_SET={bool(IG_USER_ID)} | "
        f"IG_TOKEN_SET={bool(IG_TOKEN)} | GH_TOKEN_SET={bool(GH_TOKEN)} | "
        f"PIXABAY_SET={bool(PIXABAY_KEY)}",
        flush=True,
    )
    if DRY_RUN:
        return
    missing = [k for k, v in (("IG_USER_ID", IG_USER_ID), ("IG_TOKEN", IG_TOKEN)) if not v]
    if missing:
        raise RuntimeError("Missing required GitHub Secrets: " + ", ".join(missing))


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


def extract_json(text):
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


def dedupe_beats(beats):
    cleaned = []
    prev = None
    for i, b in enumerate(beats):
        v = str(b.get("visual", "")).strip().lower()
        if v not in VISUAL_TYPES:
            v = VISUAL_TYPES[i % len(VISUAL_TYPES)]
        if v == prev:
            for cand in VISUAL_TYPES:
                if cand != prev:
                    v = cand
                    break
        q = re.sub(r"[^a-zA-Z0-9 ]+", " ", str(b.get("query", ""))).strip()[:30]
        if not q:
            q = ["watch", "gears", "clock", "metal", "time"][i % 5]
        lbl = re.sub(r"\s+", " ", str(b.get("label", ""))).strip()[:24].upper()
        cleaned.append({"say": b["say"], "query": q, "visual": v, "label": lbl})
        prev = v
    return cleaned


def generate_script(topic):
    clean = re.sub(r"\s+", " ", topic or "mechanical watch movements").strip()
    fallback = {
        "tag": "NORMIE DECODER",
        "title": clean[:60],
        "beats": dedupe_beats([
            {"say": f"A mechanical watch runs with zero battery—and {clean} shows how.",
             "query": "watch", "visual": "balance", "label": "ZERO BATTERY"},
            {"say": "Coiled spring energy feeds a gear train that steps time forward cleanly.",
             "query": "gears", "visual": "spring", "label": "STORED POWER"},
            {"say": "Balanced oscillations meter that tension into steady, predictable increments.",
             "query": "clock", "visual": "gears", "label": "TIMING RHYTHM"},
            {"say": "Synthetic ruby bearings cut wear where steel pivots spin thousands of times.",
             "query": "metal", "visual": "jewel", "label": "RUBY BEARINGS"},
            {"say": "Honest mechanical physics stays relevant long after short-lived trends fade.",
             "query": "time", "visual": "dial", "label": "BUILT TO LAST"},
        ]),
        "caption": f"How {clean} works inside mechanical watchmaking—no battery, just physical engineering.",
    }

    if not GH_TOKEN:
        print("      -> No GH_MODELS_TOKEN; using built-in script.", flush=True)
        return fallback

    hdr = {
        "Authorization": f"Bearer {GH_TOKEN}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
    }
    for model in FALLBACK_MODELS:
        if not model:
            continue
        try:
            r = requests.post(
                "https://models.github.ai/inference/chat/completions",
                headers=hdr,
                json={
                    "model": model,
                    "temperature": 0.75,
                    "messages": [
                        {"role": "system", "content": SYSTEM_PROMPT},
                        {"role": "user", "content": f"TOPIC: {clean}"},
                    ],
                },
                timeout=45,
            )
            if r.status_code != 200:
                print(f"      -> [{model}] HTTP {r.status_code}", flush=True)
                continue
            parsed = extract_json(r.json()["choices"][0]["message"]["content"])
            if isinstance(parsed, dict) and isinstance(parsed.get("beats"), list):
                raw = []
                for b in parsed["beats"][:6]:
                    say = re.sub(r"\s+", " ", str(b.get("say", ""))).strip()
                    if len(say) >= 10:
                        raw.append({
                            "say": say,
                            "query": b.get("query", ""),
                            "visual": b.get("visual", "gears"),
                            "label": b.get("label", ""),
                        })
                if len(raw) >= 4:
                    print(f"      -> Scripted via [{model}] ({len(raw)} beats)", flush=True)
                    return {
                        "tag": str(parsed.get("tag") or "NORMIE DECODER").upper()[:20],
                        "title": str(parsed.get("title") or clean)[:60],
                        "beats": dedupe_beats(raw),
                        "caption": str(parsed.get("caption") or fallback["caption"])[:260],
                    }
        except Exception as exc:
            print(f"      -> [{model}] error: {exc}", flush=True)

    print("      -> Falling back to built-in script.", flush=True)
    return fallback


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
                print(f"      -> Pixabay video HTTP {resp.status_code} for '{q}'", flush=True)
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
        except Exception as exc:
            print(f"      -> Pixabay video error ('{q}'): {exc}", flush=True)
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


def attach_pixabay_visuals(episode):
    if not PIXABAY_KEY:
        print("      -> PIXABAY_API_KEY missing; using animated watch visuals.", flush=True)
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


_FONTS = {}


def font(size, kind="head"):
    key = (int(size), kind)
    if key in _FONTS:
        return _FONTS[key]
    cands = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
    if kind == "serif":
        cands = ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf"] + cands
    for p in cands:
        if os.path.isfile(p):
            try:
                f = ImageFont.truetype(p, int(size))
                _FONTS[key] = f
                return f
            except Exception:
                pass
    f = ImageFont.load_default()
    _FONTS[key] = f
    return f


GOLD = (214, 168, 84, 255)
GOLD_D = (132, 92, 36, 255)
GOLD_L = (248, 220, 152, 255)
STEEL = (182, 188, 196, 255)
DARK = (20, 14, 9, 255)
RUBY = (176, 24, 44, 255)
RUBY_L = (240, 102, 118, 255)
AMBER = (255, 196, 84, 255)
HOLE = (0, 0, 0, 0)


def circ(d, x, y, r, fill=None, outline=None, w=1):
    d.ellipse([(x - r) * SS, (y - r) * SS, (x + r) * SS, (y + r) * SS],
              fill=fill, outline=outline, width=max(1, int(w * SS)))


def poly(d, pts, fill):
    d.polygon([(x * SS, y * SS) for x, y in pts], fill=fill)


def line(d, pts, fill, w):
    d.line([(x * SS, y * SS) for x, y in pts], fill=fill, width=max(1, int(w * SS)), joint="curve")


def text(d, x, y, s, size, fill, kind="head"):
    d.text((x * SS, y * SS), s, fill=fill, font=font(size * SS, kind), anchor="mm")


def pt(cx, cy, r, a):
    return (cx + r * math.sin(a), cy - r * math.cos(a))


TC, GC = 0.24, 0.74


def draw_gear(d, cx, cy, r, teeth, ang, holes=True):
    w = 2 * math.pi / teeth
    h = 2 * math.pi * r / teeth * 0.34
    ri, ro = r - h * 0.55, r + h * 0.45
    pts = []
    for i in range(teeth):
        a0 = ang + i * w
        for frac, rad in ((0.0, ri), (0.13, ro), (0.35, ro), (0.48, ri)):
            pts.append(pt(cx, cy, rad, a0 + frac * w))
    poly(d, pts, GOLD)
    circ(d, cx, cy, r * 0.80, fill=GOLD_D)
    circ(d, cx, cy, r * 0.72, fill=GOLD)
    if holes and r >= 80:
        spokes = 5
        gap = 0.16
        for k in range(spokes):
            a0 = ang + k * 2 * math.pi / spokes + gap
            a1 = ang + (k + 1) * 2 * math.pi / spokes - gap
            arc_o = [pt(cx, cy, r * 0.62, a0 + (a1 - a0) * j / 10) for j in range(11)]
            arc_i = [pt(cx, cy, r * 0.27, a0 + (a1 - a0) * j / 10) for j in range(10, -1, -1)]
            poly(d, arc_o + arc_i, HOLE)
    circ(d, cx, cy, max(4, r * 0.20), fill=GOLD_D)
    circ(d, cx, cy, max(2, r * 0.09), fill=DARK)


def mesh_angle(angA, nA, phi, nB):
    wA, wB = 2 * math.pi / nA, 2 * math.pi / nB
    s = angA + TC * wA - phi
    return phi + math.pi - GC * wB - s * nA / nB


def vis_gears(d, lt):
    ox, oy = 5, -75
    ax, ay, ra, na = 295 + ox, 590 + oy, 195, 40
    angA = 0.55 * lt
    phiB, rb, nb = math.radians(50), 108, 22
    bx, by = pt(ax, ay, ra + rb, phiB)
    angB = mesh_angle(angA, na, phiB, nb)
    phiC, rc, nc = math.radians(100), 68, 14
    cx_, cy_ = pt(bx, by, rb + rc, phiC)
    angC = mesh_angle(angB, nb, phiC, nc)
    draw_gear(d, ax, ay, ra, na, angA)
    draw_gear(d, bx, by, rb, nb, angB)
    draw_gear(d, cx_, cy_, rc, nc, angC)


def vis_balance(d, lt):
    cx, cy = 450, 450
    osc = 1.15 * math.sin(2 * math.pi * 0.95 * lt)
    pts = [pt(cx, cy, 28 + 132 * (i / 299), (i / 299) * 8.5 * 2 * math.pi + osc * (1 - i / 299)) for i in range(300)]
    line(d, pts, STEEL, 4)
    circ(d, cx, cy, 255, outline=GOLD, w=28)
    for k in range(3):
        line(d, [pt(cx, cy, 30, osc + k * 2 * math.pi / 3), pt(cx, cy, 240, osc + k * 2 * math.pi / 3)], GOLD_D, 18)
    circ(d, cx, cy, 44, fill=GOLD)


def hand(d, cx, cy, a, L, w, tail, fill, edge):
    dx, dy = math.sin(a), -math.cos(a)
    px, py = -dy, dx
    pts = [
        (cx + dx * L, cy + dy * L),
        (cx + dx * L * 0.8 + px * w * 0.5, cy + dy * L * 0.8 + py * w * 0.5),
        (cx - dx * tail + px * w * 0.35, cy - dy * tail + py * w * 0.35),
        (cx - dx * tail - px * w * 0.35, cy - dy * tail - py * w * 0.35),
        (cx + dx * L * 0.8 - px * w * 0.5, cy + dy * L * 0.8 - py * w * 0.5),
    ]
    poly(d, pts, edge)
    inner = [
        (cx + dx * L * 0.96, cy + dy * L * 0.96),
        (cx + dx * L * 0.8 + px * w * 0.25, cy + dy * L * 0.8 + py * w * 0.25),
        (cx - dx * tail * 0.7 + px * w * 0.18, cy - dy * tail * 0.7 + py * w * 0.18),
        (cx - dx * tail * 0.7 - px * w * 0.18, cy - dy * tail * 0.7 - py * w * 0.18),
        (cx + dx * L * 0.8 - px * w * 0.25, cy + dy * L * 0.8 - py * w * 0.25),
    ]
    poly(d, inner, fill)


def draw_watch(layer, cx, cy, R, minutes, sec_deg=None, bezel_deg=None):
    d = ImageDraw.Draw(layer)
    if bezel_deg is not None:
        circ(d, cx, cy, R * 1.18, fill=(30, 23, 15, 255), outline=GOLD_D, w=4)
        for i in range(60):
            a = math.radians(bezel_deg + i * 6)
            big = i % 5 == 0
            line(d, [pt(cx, cy, R * (1.04 if big else 1.10), a), pt(cx, cy, R * 1.16, a)], GOLD_L if big else GOLD, 4 if big else 2)
        tx, ty = pt(cx, cy, R * 1.10, math.radians(bezel_deg))
        circ(d, tx, ty, 10, fill=AMBER)
    else:
        circ(d, cx, cy, R * 1.06, fill=GOLD)
    circ(d, cx, cy, R, fill=(26, 19, 12, 255), outline=GOLD_D, w=3)
    for i in range(12):
        a = math.radians(i * 30)
        line(d, [pt(cx, cy, R * 0.78, a), pt(cx, cy, R * 0.93, a)], GOLD_L, R * 0.035 if i % 3 == 0 else R * 0.024)
    text(d, cx, cy - R * 0.44, "CHRONO", R * 0.09, GOLD, "serif")
    text(d, cx, cy - R * 0.32, "ARCHIVE", R * 0.048, (170, 128, 62, 255), "serif")
    hand(d, cx, cy, math.radians((minutes / 60.0) * 30.0), R * 0.52, R * 0.08, R * 0.12, GOLD_L, GOLD_D)
    hand(d, cx, cy, math.radians((minutes % 60.0) * 6.0), R * 0.76, R * 0.06, R * 0.14, GOLD_L, GOLD_D)
    if sec_deg is not None:
        sa = math.radians(sec_deg)
        line(d, [pt(cx, cy, -R * 0.15, sa), pt(cx, cy, R * 0.84, sa)], AMBER, 3)
    circ(d, cx, cy, R * 0.06, fill=GOLD_L)


def vis_dial(layer, lt, p):
    mins = 605.0 + 7.0 * ease_inout(p)
    draw_watch(layer, GW / 2, 450, 275, mins, sec_deg=lt * 60.0)


def vis_bezel(layer, lt, p):
    deg = -12.0 * math.sin(min(1.0, p * 2.5) * math.pi)
    draw_watch(layer, GW / 2, 450, 250, 610, bezel_deg=deg)


def vis_jewel(d, lt):
    cx, cy = GW / 2, 450
    circ(d, cx, cy, 245, fill=(36, 28, 20, 255), outline=GOLD, w=6)
    circ(d, cx, cy, 118, fill=RUBY, outline=RUBY_L, w=5)
    circ(d, cx - 32, cy - 32, 26, fill=(255, 180, 190, 140))
    circ(d, cx, cy, 40, fill=STEEL)
    circ(d, cx, cy, 18, fill=DARK)


def vis_spring(d, lt, p):
    cx, cy = GW / 2, 450
    circ(d, cx, cy, 260, outline=GOLD_D, w=12)
    turns = 6.5
    pts = [pt(cx, cy, 35 + 185 * (i / 279), (i / 279) * turns * 2 * math.pi + lt * 1.2) for i in range(280)]
    line(d, pts, GOLD_L, 5)


def render_visual(v, lt, dur):
    p = min(1.0, max(0.0, lt / max(dur, 0.1)))
    layer = Image.new("RGBA", (GW * SS, GW * SS), HOLE)
    if v == "balance":
        vis_balance(ImageDraw.Draw(layer), lt)
    elif v == "dial":
        vis_dial(layer, lt, p)
    elif v == "bezel":
        vis_bezel(layer, lt, p)
    elif v == "jewel":
        vis_jewel(ImageDraw.Draw(layer), lt)
    elif v == "spring":
        vis_spring(ImageDraw.Draw(layer), lt, p)
    else:
        vis_gears(ImageDraw.Draw(layer), lt)
    return layer.reduce(SS)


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


def build_background():
    ys = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    xs = np.linspace(0, 1, W, dtype=np.float32)[None, :]
    top = np.array([34, 24, 14], np.float32)
    bot = np.array([9, 6, 3], np.float32)
    base = (top[None, None, :] * (1 - ys[:, :, None]) + bot[None, None, :] * ys[:, :, None])
    base = np.broadcast_to(base, (H, W, 3)).copy()
    gy, gx = (ys * H - 800) / 700.0, (xs * W - 540) / 700.0
    base += np.exp(-(gx ** 2 + gy ** 2) * 2.0)[:, :, None] * np.array([118, 76, 30], np.float32)[None, None, :] * 0.55
    return Image.fromarray(np.clip(base, 0, 255).astype(np.uint8), "RGB")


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
    size = 66
    while size > 40:
        f = font(size)
        total = sum(f.getlength(w + " ") for w in words) - f.getlength(" ")
        if total <= 900:
            break
        size -= 4
    f = font(size)
    total = sum(f.getlength(w + " ") for w in words) - f.getlength(" ")
    x = W / 2 - total / 2
    y = 1470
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
    bg = build_background()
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
    reader, reader_bi, last_clip_img = None, -1, None
    for idx in range(total_frames):
        t = idx / FPS
        while bi < len(beats) - 1 and t >= vo["starts"][bi + 1]:
            bi += 1
        beat = beats[bi]
        lt = t - vo["starts"][bi]
        dur = vo["durs"][bi]
        u_ = min(1.0, max(0.0, lt / max(dur, 0.1)))
        zoom = 1.0 + 0.10 * u_ if bi % 2 == 0 else 1.10 - 0.10 * u_

        if beat.get("_clip"):
            if reader_bi != bi:
                if reader:
                    reader.kill()
                reader, reader_bi, last_clip_img = open_clip(beat["_clip"], dur), bi, None
            clip_img = read_clip_frame(reader) or last_clip_img or bg
            last_clip_img = clip_img
            zw, zh = int(W * zoom), int(H * zoom)
            frame = clip_img.resize((zw, zh), Image.Resampling.BILINEAR).crop(
                ((zw - W) // 2, (zh - H) // 2, (zw - W) // 2 + W, (zh - H) // 2 + H)
            )
            frame = Image.blend(frame, Image.new("RGB", (W, H), (12, 8, 4)), 0.18)
        elif beat.get("_photo") is not None:
            frame = bg.copy()
            photo_card = ImageOps.fit(beat["_photo"], (W, W), method=Image.Resampling.LANCZOS)
            zw = int(W * zoom)
            photo_card = photo_card.resize((zw, zw), Image.Resampling.BILINEAR).crop(
                ((zw - W) // 2, (zw - W) // 2, (zw - W) // 2 + W, (zw - W) // 2 + W)
            )
            frame.paste(photo_card, (0, 260))
        else:
            layer = render_visual(beat["visual"], lt, dur)
            if zoom > 1.001:
                z = int(GW * zoom)
                layer = layer.resize((z, z), Image.Resampling.BILINEAR)
                o = (z - GW) // 2
                layer = layer.crop((o, o, o + GW, o + GW))
            layer = layer.resize((W, W), Image.Resampling.LANCZOS)
            frame = bg.copy()
            frame.paste(layer, (0, 260), layer)

        draw = ImageDraw.Draw(frame)
        draw.text((W / 2, 185), badge, font=font(30), fill=(222, 176, 88), anchor="mm",
                  stroke_width=3, stroke_fill=(12, 8, 4))
        draw.text((W / 2, 245), episode["title"][:44], font=font(42), fill=(252, 247, 238), anchor="mm",
                  stroke_width=4, stroke_fill=(12, 8, 4))

        if beat.get("label"):
            draw.text((W / 2, 1310), beat["label"], font=font(34), fill=(246, 216, 144), anchor="mm",
                      stroke_width=3, stroke_fill=(12, 8, 4))

        if t <= last_word_end + 0.3:
            active = next((c for c in chunks if c["start"] - 0.02 <= t <= c["end"]), None)
            if active:
                draw_caption(draw, active["words"], t)
        else:
            k = min(1.0, (t - last_word_end - 0.3) / 0.5)
            c1 = tuple(int(v * k) for v in (240, 196, 98))
            c2 = tuple(int(v * k) for v in (230, 222, 206))
            draw.text((W / 2, 1430), BRAND_NAME, font=font(56), fill=c1, anchor="mm",
                      stroke_width=5, stroke_fill=(12, 8, 4))
            draw.text((W / 2, 1510), f"Follow for Episode {ep_num + 1}", font=font(36), fill=c2, anchor="mm",
                      stroke_width=4, stroke_fill=(12, 8, 4))

        proc.stdin.write(frame.tobytes())

    if reader:
        reader.kill()
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0 or not os.path.isfile(out_mp4) or os.path.getsize(out_mp4) < 10000:
        log_tail = ""
        if os.path.isfile(FFMPEG_LOG):
            with open(FFMPEG_LOG, "r", encoding="utf-8", errors="replace") as lf:
                log_tail = lf.read()[-600:]
        raise RuntimeError(f"FFmpeg render failed (rc={rc}): {log_tail}")
    print(f"      -> Rendered {out_mp4} ({os.path.getsize(out_mp4) / (1024 * 1024):.2f} MB, {total:.1f}s)", flush=True)


def publish_reel_direct(video_path, caption):
    print("[4/4] Uploading Reel to Instagram...", flush=True)
    graph_host = "https://graph.instagram.com" if IG_TOKEN.startswith("IG") else "https://graph.facebook.com"
    graph_base = f"{graph_host}/{GRAPH_VERSION}"

    create_resp = requests.post(
        f"{graph_base}/{IG_USER_ID}/media",
        data={
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true",
            "access_token": IG_TOKEN,
        },
        timeout=60,
    )
    try:
        create_data = create_resp.json()
    except Exception:
        raise RuntimeError(f"Meta container invalid response: {create_resp.text[:500]}")

    if create_resp.status_code >= 400 or not create_data.get("id"):
        raise RuntimeError(f"Container creation failed ({create_resp.status_code}): {create_data}")

    creation_id = create_data["id"]
    upload_uri = create_data.get("uri") or f"https://rupload.facebook.com/ig-api-upload/{GRAPH_VERSION}/{creation_id}"
    file_size = os.path.getsize(video_path)

    with open(video_path, "rb") as video:
        upload_response = requests.post(
            upload_uri,
            headers={
                "Authorization": f"OAuth {IG_TOKEN}",
                "offset": "0",
                "file_size": str(file_size),
                "Content-Type": "application/octet-stream",
            },
            data=video,
            timeout=300,
        )
    if upload_response.status_code >= 400:
        raise RuntimeError(f"Upload failed ({upload_response.status_code}): {upload_response.text[:500]}")

    print("      -> Upload complete. Waiting for Instagram processing...", flush=True)
    deadline = time.time() + 300
    while time.time() < deadline:
        time.sleep(8)
        status_response = requests.get(
            f"{graph_base}/{creation_id}",
            params={"fields": "status_code,status", "access_token": IG_TOKEN},
            timeout=30,
        )
        try:
            status_data = status_response.json()
        except Exception:
            raise RuntimeError(f"Status invalid response: {status_response.text[:300]}")

        if status_response.status_code >= 400 or "error" in status_data:
            raise RuntimeError(f"Processing status error: {status_data}")

        status = status_data.get("status_code")
        print(f"      -> Instagram status: {status}", flush=True)
        if status == "FINISHED":
            break
        if status in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing failed: {status_data}")
    else:
        raise TimeoutError("Instagram processing timed out after 5 minutes.")

    publish_response = requests.post(
        f"{graph_base}/{IG_USER_ID}/media_publish",
        data={"creation_id": creation_id, "access_token": IG_TOKEN},
        timeout=60,
    )
    try:
        publish_data = publish_response.json()
    except Exception:
        raise RuntimeError(f"Publish invalid response: {publish_response.text[:500]}")

    if publish_response.status_code >= 400 or not publish_data.get("id"):
        raise RuntimeError(f"Publishing failed ({publish_response.status_code}): {publish_data}")

    print(f"SUCCESS! Reel published. ID: {publish_data['id']} to {HANDLE}", flush=True)


def main():
    require_secrets()
    ep_num = next_episode_number()
    episode = generate_script(TOPIC)
    print(f"[1/4] Episode {ep_num}: {episode['title']}", flush=True)
    attach_pixabay_visuals(episode)
    vo = build_voice(episode, "voice.mp3")
    render_reel(episode, ep_num, vo, "reel.mp4")

    if DRY_RUN:
        print("DRY_RUN is enabled: skipping Instagram publish.", flush=True)
        return

    hook = episode["beats"][0]["say"]
    extra = episode.get("caption") or f"Episode {ep_num}: {episode['title']}."
    caption = f"{hook}\n\n{extra}\n\n{BRAND_NAME} ({HANDLE})\n{HASHTAGS}"
    publish_reel_direct("reel.mp4", caption)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FAILED: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
