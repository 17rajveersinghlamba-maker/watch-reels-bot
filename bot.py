"""THE CHRONO ARCHIVE - one-click watch explainer Reels."""
import asyncio
import glob
import html as _html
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
import xml.etree.ElementTree as ET

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v24.0").strip()
VOICE_NAME = os.environ.get("VOICE_NAME", "en-GB-RyanNeural").strip()
VOICE_RATE = os.environ.get("VOICE_RATE", "-2%").strip()
EPISODE_PICK = os.environ.get("EPISODE_PICK", "").strip()
VOICE_FILE = os.environ.get("VOICE_FILE", "").strip()
TOPIC = os.environ.get("TOPIC", "").strip()
GH_TOKEN = os.environ.get("GH_MODELS_TOKEN", "").strip()
MODEL = os.environ.get("MODEL", "openai/gpt-4o-mini").strip()
DRY_RUN = os.environ.get("DRY_RUN", "").strip() == "1"

BRAND_NAME = "THE CHRONO ARCHIVE"
HANDLE = "@rajveersinghlamba1"
W, H = 1080, 1920
FPS = 30
STATE_FILE = "episode_state.json"
BEAT_PAD = 0.30
TAIL = 1.2

EPISODES = [
    {
        "tag": "NORMIE DECODER",
        "title": "No battery. Still ticking.",
        "beats": [
            ("This watch has no battery, no chip, and no charger. So why is it still ticking?",
             {"v": "gears", "label": "NO BATTERY. NO CHIP."}),
            ("Inside, a tiny wheel swings back and forth about eight times every single second.",
             {"v": "balance", "label": "THE BALANCE WHEEL"}),
            ("A hair-thin coiled spring pulls it back each time, like a pendulum made of metal.",
             {"v": "balance", "label": "THE HAIRSPRING"}),
            ("Every swing lets the gears advance one small step. That's the tick you hear.",
             {"v": "gears", "label": "ONE SWING = ONE STEP"}),
            ("No battery. No software. Just a spring, some metal, and timing.",
             {"v": "balance", "label": ""}),
        ],
    },
    {
        "tag": "NORMIE DECODER",
        "title": "The one-way bezel",
        "beats": [
            ("There's a reason a dive watch bezel only turns one way, and it could save your life.",
             {"v": "bezel", "mode": "ccw", "label": "ONE WAY ONLY"}),
            ("Divers line the marker up with the minute hand to track how long they've been underwater.",
             {"v": "bezel", "mode": "ccw", "label": "TRACKING DIVE TIME"}),
            ("If it could turn both ways, a bump could make you think you'd been down for less time than you really had.",
             {"v": "bezel", "mode": "block", "label": "WRONG WAY: LOCKED"}),
            ("With a one-way ratchet, a knock can only make it look like more time has passed.",
             {"v": "bezel", "mode": "ccw", "label": "SAFE SIDE ONLY"}),
        ],
    },
    {
        "tag": "NORMIE DECODER",
        "title": "Those red stones",
        "beats": [
            ("Those little red stones inside expensive watches? They aren't for show.",
             {"v": "jewel", "label": "REAL RUBIES?"}),
            ("They're synthetic rubies, and they work as bearings.",
             {"v": "jewel", "label": "SYNTHETIC RUBY"}),
            ("Tiny steel pivots turn inside them, day and night.",
             {"v": "jewel", "label": "STEEL PIVOT"}),
            ("Ruby is hard and smooth, and it holds a microscopic drop of oil in place.",
             {"v": "jewel", "label": "HARD. SMOOTH. OILED."}),
            ("So metal doesn't grind itself down over years of wear.",
             {"v": "gears", "label": ""}),
        ],
    },
    {
        "tag": "NORMIE DECODER",
        "title": "Why ads say 10:10",
        "beats": [
            ("Almost every watch ad hides the same detail: the time is ten past ten.",
             {"v": "dial", "t0": 610, "t1": 610, "sec": "none", "label": "10:10"}),
            ("At this position, the hands stay clear of the brand name on the dial.",
             {"v": "dial", "t0": 610, "t1": 610, "sec": "none", "frame": "logo", "label": "LOGO STAYS CLEAR"}),
            ("They frame the center cleanly and open up the dial symmetry.",
             {"v": "dial", "t0": 610, "t1": 610, "sec": "none", "frame": "wedge", "label": "DIAL SYMMETRY"}),
            ("Once you spot it, you see that framing everywhere.",
             {"v": "dial", "t0": 610, "t1": 610, "sec": "none", "frame": "wedge", "label": ""}),
        ],
    },
]

HASHTAGS = "#watches #horology #watchcollector #watchfacts #mechanicalwatch #watchnerd"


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


def pick_episode(ep_num):
    if EPISODE_PICK.isdigit() and 1 <= int(EPISODE_PICK) <= len(EPISODES):
        return EPISODES[int(EPISODE_PICK) - 1]
    return EPISODES[(ep_num - 1) % len(EPISODES)]


def topic_fallback_episode(topic_str):
    clean = re.sub(r"\s+", " ", topic_str).strip()
    return {
        "tag": "WATCH SCENE",
        "title": clean[:65],
        "beats": [
            (f"Here is why collectors keep coming back to {clean}.",
             {"v": "dial", "t0": 610, "t1": 610, "sec": "sweep", "label": clean[:24].upper()}),
            ("Great watch design comes down to proportions, dial balance, and how the case sits on the wrist.",
             {"v": "gears", "label": "PROPORTIONS & CRAFT"}),
            ("Every detail on the dial and movement shows how much thought went into daily wear.",
             {"v": "balance", "label": "DAILY WEAR"}),
            ("A watch earns its place when the details still hold up up close.",
             {"v": "jewel", "label": ""}),
        ],
    }


def get_duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path]
    ).decode().strip()
    return float(out)


UA = {"User-Agent": "ChronoArchiveBot/9.1 (watch explainer reels)"}
RSS_FEEDS = [
    "https://www.hodinkee.com/articles/rss.xml",
    "https://wornandwound.com/feed/",
    "https://www.fratellowatches.com/feed/",
    "https://www.watchtime.com/feed/",
]
SKIP_WORDS = ("what's selling", "loupe", "talking watches", "podcast", "roundup", "deals",
              "gift guide", "giveaway", "sponsored", "newsletter")
VISUAL_DEFAULTS = {
    "gears": {"v": "gears"}, "balance": {"v": "balance"},
    "dial": {"v": "dial", "t0": 600, "t1": 610, "sec": "sweep"},
    "bezel": {"v": "bezel", "mode": "ccw"}, "jewel": {"v": "jewel"},
    "spring": {"v": "spring", "dir": "wind"},
}
SYSTEM_PROMPT = """You write 25-30 second Instagram Reel explainers for a watch channel called The Chrono Archive.
Audience: curious normal people, not collectors. Plain words, short sentences, zero snobbery.
Return ONLY JSON: {"skip": false, "title": "...", "tag": "WATCH SCENE" or "NORMIE DECODER", "beats": [{"say": "...", "visual": "...", "image_query": "...", "label": "..."}], "caption": "..."}
Rules:
- 4 to 6 beats. Each "say" is 9-20 words and is spoken aloud.
- Beat 1 is a scroll-stopping hook: a surprising fact, a counterintuitive claim, or a sharp question.
- "visual" is one of: photo, gears, balance, dial, bezel, jewel, spring.
- "label" is 1-4 uppercase words shown on screen, or empty.
- "caption" is one friendly sentence, no hashtags."""


def clean_text(raw):
    t = _html.unescape(raw or "")
    t = re.sub(r"<[^>]+>", " ", t)
    return re.sub(r"\s+", " ", t).strip()


def fetch_headlines():
    import requests
    items = []
    for url in RSS_FEEDS:
        try:
            r = requests.get(url, headers=UA, timeout=10)
            if r.status_code != 200:
                continue
            root = ET.fromstring(r.text)
            for it in root.findall(".//item")[:10]:
                t = clean_text(it.findtext("title"))
                d = clean_text(it.findtext("description"))
                if len(t) >= 14 and not any(b in t.lower() for b in SKIP_WORDS):
                    items.append({"title": t, "desc": d[:600]})
        except Exception:
            continue
    random.shuffle(items)
    return items


def wiki_context(q):
    import requests
    api = "https://en.wikipedia.org/w/api.php"
    try:
        r = requests.get(api, params={"action": "query", "list": "search", "srsearch": q,
                                      "srlimit": 1, "format": "json"}, headers=UA, timeout=10).json()
        hits = r.get("query", {}).get("search") or []
        if not hits:
            return ""
        title = hits[0]["title"]
        r2 = requests.get(api, params={"action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1,
                                       "titles": title, "format": "json"}, headers=UA, timeout=10).json()
        page = next(iter(r2.get("query", {}).get("pages", {}).values()), {})
        return f"{title}: {page.get('extract', '')[:1500]}"
    except Exception:
        return ""


def llm_script(topic, source):
    import requests
    if not GH_TOKEN:
        return None
    body = {"model": MODEL, "temperature": 0.8, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                         {"role": "user", "content": f"TOPIC: {topic}\nSOURCE: {source[:2500]}"}]}
    hdr = {"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json",
           "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"}
    try:
        r = requests.post("https://models.github.ai/inference/chat/completions", headers=hdr, json=body, timeout=45)
        if r.status_code != 200:
            print(f"      -> models API {r.status_code}, using built-in script", flush=True)
            return None
        return json.loads(r.json()["choices"][0]["message"]["content"])
    except Exception as exc:
        print(f"      -> models API skipped ({exc}), using built-in script", flush=True)
        return None


def script_for(topic, source):
    data = llm_script(topic, source)
    if not data or data.get("skip"):
        return None
    raw = data.get("beats") or []
    if not 4 <= len(raw) <= 7:
        return None
    rot = ["gears", "balance", "dial", "spring", "jewel", "bezel"]
    beats, photos = [], 0
    for i, b in enumerate(raw):
        say = re.sub(r"\s+", " ", str(b.get("say", ""))).strip()
        if not 15 <= len(say) <= 220:
            return None
        vis = str(b.get("visual", "")).strip().lower()
        label = str(b.get("label", ""))[:30].upper()
        fb = rot[i % len(rot)]
        q = str(b.get("image_query", "")).strip()
        if vis == "photo" and q and photos < 2:
            cfg = {"v": "photo", "q": q[:80], "fallback": fb, "label": label}
            photos += 1
        else:
            cfg = dict(VISUAL_DEFAULTS[vis if vis in VISUAL_DEFAULTS else fb])
            cfg["label"] = label
        beats.append((say, cfg))
    return {"tag": str(data.get("tag") or "WATCH SCENE").upper()[:20],
            "title": str(data.get("title") or topic)[:70], "beats": beats,
            "caption": str(data.get("caption", ""))[:220]}


def commons_image(query):
    import requests
    try:
        r = requests.get("https://commons.wikimedia.org/w/api.php", params={
            "action": "query", "generator": "search", "gsrnamespace": 6, "gsrlimit": 8,
            "gsrsearch": f"{query} filetype:bitmap", "prop": "imageinfo",
            "iiprop": "url|extmetadata|size|mime", "iiurlwidth": 1200, "format": "json"},
            headers=UA, timeout=12).json()
        pages = sorted(r.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
        for pg in pages:
            ii = (pg.get("imageinfo") or [{}])[0]
            if ii.get("mime") not in ("image/jpeg", "image/png"):
                continue
            if ii.get("width", 0) < 800 or ii.get("height", 0) < 600:
                continue
            if "logo" in pg.get("title", "").lower():
                continue
            ir = requests.get(ii.get("thumburl") or ii["url"], headers=UA, timeout=15)
            if ir.status_code != 200:
                continue
            return Image.open(io.BytesIO(ir.content)).convert("RGB")
    except Exception:
        return None
    return None


def attach_photos(ep):
    found = 0
    for i, (say, cfg) in enumerate(ep["beats"]):
        if cfg.get("v") != "photo":
            continue
        im = commons_image(cfg["q"])
        if im:
            cfg["_img"] = im
            found += 1
        else:
            new = dict(VISUAL_DEFAULTS[cfg.get("fallback", "dial")])
            new["label"] = cfg.get("label", "")
            ep["beats"][i] = (say, new)
    print(f"      -> photos found: {found}", flush=True)


def build_episode(ep_num, state):
    if EPISODE_PICK.isdigit():
        return pick_episode(ep_num), None
    if TOPIC:
        ep = script_for(TOPIC, wiki_context(TOPIC) or TOPIC)
        return (ep or topic_fallback_episode(TOPIC)), None
    for item in fetch_headlines():
        if item["title"] in state["seen"]:
            continue
        ep = script_for(item["title"], f"{item['title']}. {item['desc']}")
        if ep:
            return ep, item["title"]
    return pick_episode(ep_num), None


async def _tts_one(text, path, voice):
    import edge_tts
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
    try:
        return asyncio.run(_tts_one(text, path, VOICE_NAME))
    except Exception:
        return asyncio.run(_tts_one(text, path, "en-US-GuyNeural"))


def even_timings(text, dur):
    words = text.split()
    weights = [len(w) + 2 for w in words]
    total = sum(weights)
    out, t = [], 0.0
    for w, wt in zip(words, weights):
        step = dur * wt / total
        out.append({"word": w, "start": t, "end": t + step})
        t += step
    return out


def build_voice(episode, out_mp3="voice.mp3"):
    print(f"[2/5] Voicing {len(episode['beats'])} beats ({VOICE_NAME})...", flush=True)
    paths, starts, durs, timings = [], [], [], []
    cursor = 0.0
    n = len(episode["beats"])
    for i, (text, _cfg) in enumerate(episode["beats"]):
        p = f"beat_{i}.mp3"
        words = synth_beat(text, p)
        if not os.path.isfile(p) or os.path.getsize(p) < 1500:
            raise RuntimeError("Voice generation failed.")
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
    pcm = (np.clip(sig, -1, 1) * 30000).astype("<i2")
    with wave.open(path, "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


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


SS = 2
GW = 900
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


def label(d, s):
    if s:
        text(d, GW / 2, 868, s, 34, GOLD_L)


def vis_gears(d, lt, p, cfg):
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
    label(d, cfg.get("label", ""))


def vis_balance(d, lt, p, cfg):
    cx, cy = 450, 440
    osc = 1.15 * math.sin(2 * math.pi * 0.9 * lt)
    pts = [pt(cx, cy, 28 + 132 * (i / 299), (i / 299) * 8.5 * 2 * math.pi + osc * (1 - i / 299)) for i in range(300)]
    line(d, pts, STEEL, 4)
    circ(d, cx, cy, 250, outline=GOLD, w=28)
    for k in range(3):
        line(d, [pt(cx, cy, 30, osc + k * 2 * math.pi / 3), pt(cx, cy, 236, osc + k * 2 * math.pi / 3)], GOLD_D, 18)
    circ(d, cx, cy, 42, fill=GOLD)
    label(d, cfg.get("label", ""))


def hand(d, cx, cy, a, L, w, tail, fill, edge):
    dx, dy = math.sin(a), -math.cos(a)
    px, py = -dy, dx

    def P(f, o):
        return (cx + dx * f + px * o, cy + dy * f + py * o)

    pts = [P(L, 0), P(L * 0.8, w * 0.5), P(-tail, w * 0.36), P(-tail, -w * 0.36), P(L * 0.8, -w * 0.5)]
    poly(d, pts, edge)
    inner = [P(L * 0.96, 0), P(L * 0.8, w * 0.28), P(-tail * 0.8, w * 0.2), P(-tail * 0.8, -w * 0.2), P(L * 0.8, -w * 0.28)]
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
    hr_ang = math.radians((minutes / 60.0) * 30.0)
    min_ang = math.radians((minutes % 60.0) * 6.0)
    hand(d, cx, cy, hr_ang, R * 0.52, R * 0.08, R * 0.12, GOLD_L, GOLD_D)
    hand(d, cx, cy, min_ang, R * 0.76, R * 0.06, R * 0.14, GOLD_L, GOLD_D)
    if sec_deg is not None:
        s_ang = math.radians(sec_deg)
        line(d, [pt(cx, cy, -R * 0.15, s_ang), pt(cx, cy, R * 0.84, s_ang)], AMBER, 3)
    circ(d, cx, cy, R * 0.06, fill=GOLD_L)


def vis_dial(layer, lt, p, cfg):
    t0 = cfg.get("t0", 610)
    t1 = cfg.get("t1", 610)
    mins = t0 + (t1 - t0) * p
    sec_mode = cfg.get("sec", "sweep")
    sec_deg = None
    if sec_mode == "sweep":
        sec_deg = lt * 60.0
    elif sec_mode == "tick":
        sec_deg = math.floor(lt) * 6.0
    draw_watch(layer, GW / 2, 440, 270, mins, sec_deg=sec_deg)
    label(ImageDraw.Draw(layer), cfg.get("label", ""))


def vis_bezel(layer, lt, p, cfg):
    mode = cfg.get("mode", "ccw")
    if mode == "block":
        deg = -12.0 * math.sin(min(1.0, p * 2.5) * math.pi)
    else:
        deg = -35.0 * p
    draw_watch(layer, GW / 2, 440, 245, 610, bezel_deg=deg)
    label(ImageDraw.Draw(layer), cfg.get("label", ""))


def vis_jewel(d, lt, p, cfg):
    cx, cy = GW / 2, 440
    circ(d, cx, cy, 240, fill=(36, 28, 20, 255), outline=GOLD, w=6)
    circ(d, cx, cy, 115, fill=RUBY, outline=RUBY_L, w=5)
    circ(d, cx - 32, cy - 32, 26, fill=(255, 180, 190, 140))
    circ(d, cx, cy, 38, fill=STEEL)
    circ(d, cx, cy, 18, fill=DARK)
    label(d, cfg.get("label", ""))


def vis_spring(d, lt, p, cfg):
    cx, cy = GW / 2, 440
    circ(d, cx, cy, 255, outline=GOLD_D, w=12)
    turns = 6.5
    pts = []
    for i in range(280):
        f = i / 279
        r = 35 + 185 * f
        a = f * turns * 2 * math.pi + lt * (1.2 if cfg.get("dir") == "wind" else -0.8)
        pts.append(pt(cx, cy, r, a))
    line(d, pts, GOLD_L, 5)
    label(d, cfg.get("label", ""))


def render_beat_frame(cfg, lt, p):
    v = cfg.get("v", "gears")
    if v == "photo" and "_img" in cfg:
        bg = ImageOps.fit(cfg["_img"], (GW, GW), method=Image.Resampling.LANCZOS)
        return bg.convert("RGBA")
    layer = Image.new("RGBA", (GW * SS, GW * SS), HOLE)
    d = ImageDraw.Draw(layer)
    if v == "balance":
        vis_balance(d, lt, p, cfg)
    elif v == "dial":
        vis_dial(layer, lt, p, cfg)
    elif v == "bezel":
        vis_bezel(layer, lt, p, cfg)
    elif v == "jewel":
        vis_jewel(d, lt, p, cfg)
    elif v == "spring":
        vis_spring(d, lt, p, cfg)
    else:
        vis_gears(d, lt, p, cfg)
    return layer.resize((GW, GW), Image.Resampling.LANCZOS)


def render_reel(episode, timeline, voice_mp3="voice.mp3", out_mp4="reel.mp4"):
    print("[3/5] Rendering explainer Reel...", flush=True)
    total_dur = max(10.0, float(timeline["total"]))
    total_frames = int(total_dur * FPS)
    music_wav = "music.wav"
    build_music(music_wav, total_dur)

    all_words = [w for grp in timeline["words"] for w in grp]
    chunks = []
    for i in range(0, len(all_words), 4):
        grp = all_words[i:i + 4]
        chunks.append({"words": grp, "start": grp[0]["start"], "end": grp[-1]["end"] + 0.14})

    f_tag = font(28, "head")
    f_title = font(42, "head")
    f_cap = font(46, "head")

    cmd = [
        "ffmpeg", "-y",
        "-f", "rawvideo", "-vcodec", "rawvideo",
        "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
        "-i", "-",
        "-i", voice_mp3,
        "-i", music_wav,
        "-filter_complex",
        "[1:a]volume=1.35[v];[2:a]volume=0.22[m];[v][m]amix=inputs=2:duration=first:dropout_transition=2[aout]",
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart",
        "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
        "-t", f"{total_dur:.2f}",
        out_mp4,
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=subprocess.PIPE)

    starts = timeline["starts"]
    durs = timeline["durs"]
    beats = episode["beats"]

    for idx in range(total_frames):
        t = idx / FPS
        b_idx = len(beats) - 1
        for i, st in enumerate(starts):
            if st <= t < st + durs[i]:
                b_idx = i
                break
        lt = max(0.0, t - starts[b_idx])
        p = ease(lt / max(durs[b_idx], 0.1))

        bg = Image.new("RGB", (W, H), (20, 14, 9))
        vis = render_beat_frame(beats[b_idx][1], lt, p).convert("RGB")
        vis_resized = ImageOps.fit(vis, (W, 960), method=Image.Resampling.BILINEAR)
        bg.paste(vis_resized, (0, 460))

        draw = ImageDraw.Draw(bg)
        draw.text((W // 2, 170), episode["tag"], fill=(214, 168, 84), font=f_tag, anchor="mm")
        draw.text((W // 2, 235), episode["title"][:42], fill=(252, 248, 240), font=f_title, anchor="mm")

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
            y0 = 1530
            for j, ln in enumerate(lines[:3]):
                draw.text((W // 2 + 2, y0 + j * 64 + 2), ln, fill=(10, 7, 4), font=f_cap, anchor="mm")
                draw.text((W // 2, y0 + j * 64), ln, fill=(252, 248, 240) if j < len(lines) - 1 else (232, 186, 92), font=f_cap, anchor="mm")

        draw.rectangle((0, H - 8, int((t / total_dur) * W), H), fill=(214, 168, 84))
        proc.stdin.write(bg.tobytes())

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

    import requests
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
    state = read_state()
    ep_num = state["episode"] + 1
    episode, used_headline = build_episode(ep_num, state)
    attach_photos(episode)
    timeline = build_voice(episode, "voice.mp3")
    render_reel(episode, timeline, "voice.mp3", "reel.mp4")

    seen = list(state["seen"])
    if used_headline:
        seen.append(used_headline)
    save_state(ep_num, seen)

    if DRY_RUN:
        print("[DRY_RUN=1] Skipping Instagram publish.", flush=True)
        return

    spoken_full = " ".join(b[0] for b in episode["beats"])
    caption = (
        f"{episode['title']}\n\n{spoken_full}\n\n"
        f"{BRAND_NAME} ({HANDLE})\n{HASHTAGS}"
    )
    publish_reel_direct("reel.mp4", caption)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FAILED: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
