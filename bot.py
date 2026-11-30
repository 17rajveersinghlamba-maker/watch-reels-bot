"""THE CHRONO ARCHIVE - zero-upload, one-click watch explainer Reels."""
import asyncio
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
from PIL import Image, ImageDraw, ImageFont

IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v24.0").strip()
VOICE_NAME = os.environ.get("VOICE_NAME", "en-GB-RyanNeural").strip()
VOICE_RATE = os.environ.get("VOICE_RATE", "-2%").strip()
EPISODE_PICK = os.environ.get("EPISODE_PICK", "").strip()
TOPIC = os.environ.get("TOPIC", "").strip()
GH_TOKEN = os.environ.get("GH_MODELS_TOKEN", "").strip()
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
GW = 900
SS = 2
STATE_FILE = "episode_state.json"
FFMPEG_LOG = "ffmpeg.log"
BEAT_PAD = 0.25
TAIL = 1.0

ANIM_TYPES = ("gears", "balance", "dial", "bezel", "jewel", "spring")
VISUAL_DEFAULTS = {
    "gears": {"v": "gears"},
    "balance": {"v": "balance"},
    "dial": {"v": "dial", "t0": 605, "t1": 612, "sec": "sweep"},
    "bezel": {"v": "bezel", "mode": "ccw"},
    "jewel": {"v": "jewel"},
    "spring": {"v": "spring", "dir": "wind"},
}

EPISODES = [
    {
        "tag": "NORMIE DECODER",
        "title": "No battery. Still ticking.",
        "beats": [
            ("This watch has zero battery and zero chip—yet a tiny wheel swings eight times a second.",
             {"v": "balance", "label": "NO BATTERY"}),
            ("A hair-thin coiled spring pulls it back every swing like a metal pendulum.",
             {"v": "spring", "dir": "wind", "label": "THE HAIRSPRING"}),
            ("Each swing lets meshed gears advance one tiny step forward.",
             {"v": "gears", "label": "GEAR TRAIN"}),
            ("Tiny synthetic rubies hold micro-drops of oil where steel pivots spin.",
             {"v": "jewel", "label": "JEWEL BEARINGS"}),
            ("No charging cable, no software—just spring tension and clean mechanics.",
             {"v": "dial", "t0": 608, "t1": 612, "sec": "sweep", "label": "PURE MECHANICS"}),
        ],
    },
    {
        "tag": "NORMIE DECODER",
        "title": "The one-way bezel",
        "beats": [
            ("A real dive watch bezel refuses to turn clockwise—and that lock protects divers.",
             {"v": "bezel", "mode": "ccw", "label": "ONE WAY ONLY"}),
            ("Divers line the marker up with the minute hand to track elapsed time.",
             {"v": "dial", "t0": 600, "t1": 615, "sec": "sweep", "label": "ELAPSED TIME"}),
            ("If a bump knocked it backward, it could make time spent underwater look shorter.",
             {"v": "bezel", "mode": "block", "label": "REVERSE LOCKED"}),
            ("A spring-loaded click mechanism keeps motion strictly one direction.",
             {"v": "gears", "label": "RATCHET ACTION"}),
            ("It errs on the safe side so a bump never lies about your time.",
             {"v": "spring", "dir": "wind", "label": "SAFE SIDE ONLY"}),
        ],
    },
    {
        "tag": "NORMIE DECODER",
        "title": "Those red stones",
        "beats": [
            ("The red stones inside a mechanical movement aren't decoration—they're friction armor.",
             {"v": "jewel", "label": "SYNTHETIC RUBY"}),
            ("Steel gear pivots spin constantly inside ultra-hard synthetic corundum.",
             {"v": "gears", "label": "STEEL ON RUBY"}),
            ("Smooth jewel surfaces hold a tiny drop of oil right where it's needed.",
             {"v": "spring", "dir": "unwind", "label": "OIL RETENTION"}),
            ("That keeps metal from grinding itself down over years of wear.",
             {"v": "balance", "label": "LONG LIFE"}),
            ("Small mechanical details are why good watches outlast trends.",
             {"v": "dial", "t0": 610, "t1": 612, "sec": "sweep", "label": ""}),
        ],
    },
    {
        "tag": "NORMIE DECODER",
        "title": "Why ads say 10:10",
        "beats": [
            ("Almost every watch ad parks the hands near ten past ten—and it's a framing trick.",
             {"v": "dial", "t0": 610, "t1": 610, "sec": "none", "label": "10:10 FRAMING"}),
            ("At ten-ten, the hands avoid blocking the logo or sub-dials.",
             {"v": "gears", "label": "CLEAR DIAL"}),
            ("That angle opens up symmetry across the center of the watch face.",
             {"v": "balance", "label": "VISUAL BALANCE"}),
            ("Clean proportions keep the eye locked on the dial details.",
             {"v": "jewel", "label": "DIAL DETAILS"}),
            ("Once you notice it, you spot that framing on watch ads everywhere.",
             {"v": "spring", "dir": "wind", "label": ""}),
        ],
    },
]

HASHTAGS = "#watches #horology #watchcollector #watchfacts #mechanicalwatch #watchnerd"

SYSTEM_PROMPT = """You write 20-30 second Instagram Reel explainers for The Chrono Archive.
Plain English, sharp hook in beat 1, no filler or hype cliches.
Return ONLY JSON:
{"skip": false, "title": "...", "tag": "WATCH SCENE" or "NORMIE DECODER", "beats": [{"say": "...", "visual": "gears|balance|dial|bezel|jewel|spring", "label": "..."}], "caption": "..."}
Rules:
- 5 to 6 beats. Each "say" is 9-18 words.
- Never use the same "visual" on two consecutive beats.
- "label" is 1-3 uppercase words or empty."""


def require_secrets():
    if DRY_RUN:
        return
    missing = [k for k, v in (("IG_USER_ID", IG_USER_ID), ("IG_TOKEN", IG_TOKEN)) if not v]
    if missing:
        raise RuntimeError("Missing GitHub Actions secrets: " + ", ".join(missing))


def read_state():
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as f:
            d = json.load(f)
            return {"episode": int(d.get("episode", 0)), "seen": list(d.get("seen", []))}
    except Exception:
        return {"episode": 0, "seen": []}


def save_state(ep, seen):
    try:
        with open(STATE_FILE, "w", encoding="utf-8") as f:
            json.dump({"episode": ep, "seen": seen[-40:]}, f)
    except Exception:
        pass


def get_duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path]
    ).decode().strip()
    return float(out)


def ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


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


def llm_script(topic):
    if not GH_TOKEN:
        return None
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
                        {"role": "user", "content": f"TOPIC: {topic}"},
                    ],
                },
                timeout=35,
            )
            if r.status_code != 200:
                print(f"      -> [{m}] HTTP {r.status_code}, trying next...", flush=True)
                continue
            parsed = extract_json_object(r.json()["choices"][0]["message"]["content"])
            if isinstance(parsed, dict) and isinstance(parsed.get("beats"), list):
                return parsed
        except Exception as exc:
            print(f"      -> [{m}] skipped ({exc})", flush=True)
    return None


def dedupe_beats(beats):
    out = []
    prev = None
    for idx, (say, cfg) in enumerate(beats):
        v = str(cfg.get("v", "gears")).lower()
        if v not in ANIM_TYPES:
            v = ANIM_TYPES[idx % len(ANIM_TYPES)]
        if v == prev:
            for cand in ANIM_TYPES:
                if cand != prev:
                    v = cand
                    break
        ncfg = dict(VISUAL_DEFAULTS[v])
        ncfg["v"] = v
        ncfg["label"] = str(cfg.get("label", ""))[:28].upper()
        out.append((say, ncfg))
        prev = v
    return out


def build_episode(ep_num):
    if TOPIC:
        clean = re.sub(r"\s+", " ", TOPIC).strip()
        ai = llm_script(clean)
        if ai and not ai.get("skip"):
            raw_beats = []
            for b in ai["beats"][:6]:
                say = re.sub(r"\s+", " ", str(b.get("say", ""))).strip()
                if len(say) >= 12:
                    raw_beats.append((say, {"v": b.get("visual", "gears"), "label": b.get("label", "")}))
            if len(raw_beats) >= 4:
                return {
                    "tag": str(ai.get("tag") or "WATCH SCENE").upper()[:20],
                    "title": str(ai.get("title") or clean)[:65],
                    "beats": dedupe_beats(raw_beats),
                    "caption": str(ai.get("caption") or f"Exploring {clean} on The Chrono Archive.")[:200],
                }

        fallback_beats = [
            (f"Here's what stands out about {clean} when you look past the hype.",
             {"v": "dial", "label": clean[:22].upper()}),
            ("Proportions, dial balance, and how a case wears on the wrist matter most.",
             {"v": "gears", "label": "PROPORTIONS"}),
            ("Inside, a balance wheel and spring regulate time without a battery.",
             {"v": "balance", "label": "MECHANICS"}),
            ("Clean finishing and thoughtful details are what keep a piece interesting.",
             {"v": "jewel", "label": "DETAILS"}),
            ("Good watchmaking earns attention over time, not just on launch day.",
             {"v": "spring", "dir": "wind", "label": ""}),
        ]
        return {
            "tag": "WATCH SCENE",
            "title": clean[:65],
            "beats": dedupe_beats(fallback_beats),
            "caption": f"A quick look at {clean} on The Chrono Archive.",
        }

    idx = (int(EPISODE_PICK) - 1) if (EPISODE_PICK.isdigit() and 1 <= int(EPISODE_PICK) <= len(EPISODES)) else ((ep_num - 1) % len(EPISODES))
    base_ep = json.loads(json.dumps(EPISODES[idx]))
    base_ep["beats"] = dedupe_beats(base_ep["beats"])
    return base_ep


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
    for i, (text, _cfg) in enumerate(episode["beats"]):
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
GOLD_D = (140, 98, 40, 255)
GOLD_L = (246, 216, 144, 255)
STEEL = (178, 184, 192, 255)
DARK = (22, 15, 9, 255)
RUBY = (170, 22, 42, 255)
RUBY_L = (236, 92, 108, 255)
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
    ox, oy = 5, -85
    ax, ay, ra, na = 290 + ox, 600 + oy, 200, 40
    angA = 0.5 * lt
    phiB, rb, nb = math.radians(50), 110, 22
    bx, by = pt(ax, ay, ra + rb, phiB)
    angB = mesh_angle(angA, na, phiB, nb)
    phiC, rc, nc = math.radians(100), 70, 14
    cx_, cy_ = pt(bx, by, rb + rc, phiC)
    angC = mesh_angle(angB, nb, phiC, nc)
    draw_gear(d, ax, ay, ra, na, angA)
    draw_gear(d, bx, by, rb, nb, angB)
    draw_gear(d, cx_, cy_, rc, nc, angC)


def vis_balance(d, lt):
    cx, cy = 450, 440
    osc = 1.15 * math.sin(2 * math.pi * 0.9 * lt)
    pts = [pt(cx, cy, 28 + 132 * (i / 299), (i / 299) * 8.5 * 2 * math.pi + osc * (1 - i / 299)) for i in range(300)]
    line(d, pts, STEEL, 4)
    circ(d, cx, cy, 250, outline=GOLD, w=28)
    for k in range(3):
        line(d, [pt(cx, cy, 30, osc + k * 2 * math.pi / 3), pt(cx, cy, 236, osc + k * 2 * math.pi / 3)], GOLD_D, 18)
    circ(d, cx, cy, 42, fill=GOLD)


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


def vis_dial(layer, lt, p, cfg):
    mins = cfg.get("t0", 605) + (cfg.get("t1", 612) - cfg.get("t0", 605)) * ease(p)
    sec = lt * 60.0 if cfg.get("sec") == "sweep" else None
    draw_watch(layer, GW / 2, 440, 270, mins, sec_deg=sec)


def vis_bezel(layer, lt, p, cfg):
    deg = -12.0 * math.sin(min(1.0, p * 2.5) * math.pi) if cfg.get("mode") == "block" else -35.0 * p
    draw_watch(layer, GW / 2, 440, 245, 610, bezel_deg=deg)


def vis_jewel(d, lt):
    cx, cy = GW / 2, 440
    circ(
