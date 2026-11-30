"""THE CHRONO ARCHIVE - one-click watch explainer Reels.

No scraped images, no RSS text. Every Reel is a hand-written script narrated by a
neural voice over original animated watch-mechanism graphics drawn in code.
"""
import asyncio
import glob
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

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

IG_USER_ID = os.environ.get("IG_USER_ID", "").strip()
IG_TOKEN = os.environ.get("IG_TOKEN", "").strip()
GRAPH_VERSION = os.environ.get("GRAPH_VERSION", "v24.0").strip()
VOICE_NAME = os.environ.get("VOICE_NAME", "en-US-AndrewMultilingualNeural").strip()
VOICE_RATE = os.environ.get("VOICE_RATE", "+0%").strip()
EPISODE_PICK = os.environ.get("EPISODE_PICK", "").strip()
VOICE_FILE = os.environ.get("VOICE_FILE", "").strip()
TOPIC = os.environ.get("TOPIC", "").strip()
GH_TOKEN = os.environ.get("GH_MODELS_TOKEN", "").strip()
MODEL = os.environ.get("MODEL", "openai/gpt-4o-mini").strip()
DRY_RUN = os.environ.get("DRY_RUN", "").strip() == "1"  # render only, no posting

BRAND_NAME = "THE CHRONO ARCHIVE"
HANDLE = "@rajveersinghlamba1"
W, H = 1080, 1920
FPS = 30
STATE_FILE = "episode_state.json"
BEAT_PAD = 0.35  # silence after each spoken line
TAIL = 1.4       # end card length

# ---------------------------------------------------------------- scripts --
# Each beat = one spoken line + one animated visual.
# visuals: gears | balance | dial | bezel | jewel | spring
EPISODES = [
    {
        "tag": "NORMIE DECODER",
        "title": "No battery. Still ticking.",
        "beats": [
            ("This watch has no battery, no chip, and no charger. So why is it still ticking?",
             {"v": "gears", "label": "NO BATTERY. NO CHIP."}),
            ("Inside, a tiny wheel swings back and forth about eight times every single second.",
             {"v": "balance", "label": "SLOWED DOWN"}),
            ("A hair-thin coiled spring pulls it back each time, like a pendulum made of metal.",
             {"v": "balance", "label": "THE HAIRSPRING"}),
            ("Every swing lets the gears advance one small step. That's the tick you hear.",
             {"v": "gears", "label": "ONE SWING = ONE STEP"}),
            ("No battery. No software. Just a spring, some metal, and perfect timing.",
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
            ("With a one-way ratchet, a knock can only make it look like more time has passed. So you surface early, never late.",
             {"v": "bezel", "mode": "ccw", "label": "ERRS ON THE SAFE SIDE"}),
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
            ("Ruby is incredibly hard and smooth, and it holds a microscopic drop of oil in place.",
             {"v": "jewel", "label": "HARD. SMOOTH. OILED."}),
            ("So the metal never grinds itself down, and a well-kept watch can outlive its owner.",
             {"v": "gears", "label": ""}),
        ],
    },
    {
        "tag": "NORMIE DECODER",
        "title": "Why ads say 10:10",
        "beats": [
            ("Almost every watch ad hides the same secret: the time is always ten past ten.",
             {"v": "dial", "t0": 360, "t1": 610, "sec": "none", "label": "10:10"}),
            ("It's not a coincidence. At this time, the hands stay clear of the logo.",
             {"v": "dial", "t0": 610, "t1": 610, "sec": "none", "frame": "logo", "label": "THE LOGO STAYS CLEAR"}),
            ("They frame the brand name, and the symmetry looks a lot like a smile.",
             {"v": "dial", "t0": 610, "t1": 610, "sec": "none", "frame": "wedge", "label": "SYMMETRY"}),
            ("Whether that's psychology or just habit, the entire industry now copies it.",
             {"v": "dial", "t0": 610, "t1": 610, "sec": "none", "frame": "wedge", "label": ""}),
        ],
    },
    {
        "tag": "NORMIE DECODER",
        "title": "Two days, no battery",
        "beats": [
            ("How does a watch keep running for two days without a battery?",
             {"v": "spring", "dir": "wind", "label": "THE MAINSPRING"}),
            ("When you wind it, you're tightening a coiled spring called the mainspring.",
             {"v": "spring", "dir": "wind", "label": "WINDING"}),
            ("As it slowly unwinds, that stored energy travels through a train of gears.",
             {"v": "spring", "dir": "unwind", "label": "STORED ENERGY"}),
            ("The escapement chops it into tiny, perfectly timed pulses.",
             {"v": "balance", "label": "THE ESCAPEMENT SETS THE PACE"}),
            ("Wind it fully, and most mechanical watches keep going for around two days.",
             {"v": "gears", "label": ""}),
        ],
    },
    {
        "tag": "NORMIE DECODER",
        "title": "Tick vs sweep",
        "beats": [
            ("Mechanical watches don't tick like quartz ones. Here's the weird reason why.",
             {"v": "dial", "t0": 610, "t1": 612, "sec": "sweep", "label": ""}),
            ("A quartz watch moves its second hand once every second. Tick. Tick. Tick.",
             {"v": "dial", "t0": 610, "t1": 611, "sec": "tick", "label": "QUARTZ: ONE STEP A SECOND"}),
            ("A mechanical watch beats about eight times a second, so the hand moves in tiny steps.",
             {"v": "dial", "t0": 610, "t1": 611, "sec": "sweep", "label": "MECHANICAL: 8 BEATS A SECOND"}),
            ("Your eye can't see the steps, so it reads as one smooth sweep.",
             {"v": "dial", "t0": 610, "t1": 612, "sec": "sweep", "label": "THE SWEEP"}),
        ],
    },
]

HASHTAGS = "#watches #horology #watchcollector #watchfacts #mechanicalwatch #watchnerd"

# ------------------------------------------------------------- utilities --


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
        idx = int(EPISODE_PICK) - 1
    else:
        idx = (ep_num - 1) % len(EPISODES)
    return EPISODES[idx]


def get_duration(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path]
    ).decode().strip()
    return float(out)


def ease(x):
    x = min(1.0, max(0.0, x))
    return x * x * (3 - 2 * x)


# ------------------------------------------------- topics, script, photos --
import html as _html
import io
import xml.etree.ElementTree as ET

UA = {"User-Agent": "ChronoArchiveBot/9.0 (watch explainer reels)"}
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
SYSTEM_PROMPT = """You write 30-second Instagram Reel explainers for a watch channel called The Chrono Archive.
Audience: curious normal people, not collectors. Plain words, short sentences, zero snobbery.
Return ONLY JSON: {"skip": false, "title": "...", "tag": "WATCH SCENE" or "NORMIE DECODER", "beats": [{"say": "...", "visual": "...", "image_query": "...", "label": "..."}], "caption": "..."}
Rules:
- 5 or 6 beats. Each "say" is 9-20 words and is spoken aloud.
- Beat 1 is a scroll-stopping hook: a surprising fact, a counterintuitive claim, or a sharp question. Never use 'nobody expected', 'got everyone talking', 'game changer', or 'you won't believe'.
- Then explain what it is and why it matters or how it works in plain English, and end on a clean payoff line.
- Use ONLY facts found in the SOURCE text or well-established general knowledge. Never invent specs, prices, dates or quotes. If unsure, speak generally.
- If the topic is not about watches, watchmaking or horology, return {"skip": true}.
- "visual" is one of: photo, gears, balance, dial, bezel, jewel, spring. If the topic is one specific watch or brand, beat 1 MUST be a photo. Use "photo" (max 3 beats) when naming a specific watch, brand or person, and put a short specific search phrase in image_query (e.g. "Rolex Submariner"). Otherwise pick the animation that best fits the mechanism discussed. Do not use the same animation more than twice in a row.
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
        hits = r["query"]["search"]
        if not hits:
            return ""
        title = hits[0]["title"]
        r2 = requests.get(api, params={"action": "query", "prop": "extracts", "exintro": 1, "explaintext": 1,
                                       "titles": title, "format": "json"}, headers=UA, timeout=10).json()
        page = next(iter(r2["query"]["pages"].values()))
        return f"{title}: {page.get('extract', '')[:1500]}"
    except Exception:
        return ""


def llm_script(topic, source):
    import requests
    if not GH_TOKEN:
        print("      -> no GH_MODELS_TOKEN, skipping AI script", flush=True)
        return None
    body = {"model": MODEL, "temperature": 0.8, "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                         {"role": "user", "content": f"TOPIC: {topic}\nSOURCE: {source[:2500]}"}]}
    hdr = {"Authorization": f"Bearer {GH_TOKEN}", "Accept": "application/vnd.github+json",
           "X-GitHub-Api-Version": "2022-11-28", "Content-Type": "application/json"}
    for _ in range(2):
        try:
            r = requests.post("https://models.github.ai/inference/chat/completions", headers=hdr, json=body, timeout=60)
            if r.status_code != 200:
                print(f"      -> models API {r.status_code}: {r.text[:200]}", flush=True)
                time.sleep(4)
                continue
            return json.loads(r.json()["choices"][0]["message"]["content"])
        except Exception as exc:
            print(f"      -> models API error: {exc}", flush=True)
            time.sleep(3)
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
        if not 20 <= len(say) <= 220:
            return None
        vis = str(b.get("visual", "")).strip().lower()
        label = str(b.get("label", ""))[:30].upper()
        fb = rot[i % len(rot)]
        q = str(b.get("image_query", "")).strip()
        if vis == "photo" and q and photos < 3:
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
    """Freely licensed photo (CC BY / CC BY-SA / CC0 / public domain) from Wikimedia Commons."""
    import requests
    try:
        r = requests.get("https://commons.wikimedia.org/w/api.php", params={
            "action": "query", "generator": "search", "gsrnamespace": 6, "gsrlimit": 12,
            "gsrsearch": f"{query} filetype:bitmap", "prop": "imageinfo",
            "iiprop": "url|extmetadata|size|mime", "iiurlwidth": 1400, "format": "json"},
            headers=UA, timeout=15).json()
        pages = sorted(r.get("query", {}).get("pages", {}).values(), key=lambda p: p.get("index", 99))
        for pg in pages:
            ii = (pg.get("imageinfo") or [{}])[0]
            if ii.get("mime") not in ("image/jpeg", "image/png"):
                continue
            if ii.get("width", 0) < 900 or ii.get("height", 0) < 700:
                continue
            md = ii.get("extmetadata", {})
            lic = clean_text(md.get("LicenseShortName", {}).get("value", ""))
            ll = lic.lower()
            if not (ll.startswith("cc by") or ll.startswith("cc0") or "public domain" in ll):
                continue
            if "logo" in pg.get("title", "").lower():
                continue
            ir = requests.get(ii.get("thumburl") or ii["url"], headers=UA, timeout=20)
            if ir.status_code != 200:
                continue
            im = Image.open(io.BytesIO(ir.content)).convert("RGB")
            artist = clean_text(md.get("Artist", {}).get("value", "")) or "Unknown"
            return im, f"{artist[:50]} / {lic} / Wikimedia Commons"
    except Exception as exc:
        print(f"      -> image lookup failed for '{query}': {exc}", flush=True)
    return None


def attach_photos(ep):
    local = local_photos()
    if local:
        n = len(ep["beats"])
        k = min(len(local), n)
        idxs = [0] if k == 1 else sorted(set(round(i * (n - 1) / (k - 1)) for i in range(k)))
        for img, i in zip(local, idxs):
            say, cfg = ep["beats"][i]
            ep["beats"][i] = (say, {"v": "photo", "_img": img, "label": cfg.get("label", "")})
        ep["credits"] = []
        print(f"      -> using {min(len(local), len(idxs))} photo(s) from media/", flush=True)
        return
    credits = []
    for i, (say, cfg) in enumerate(ep["beats"]):
        if cfg.get("v") != "photo":
            continue
        got = commons_image(cfg["q"])
        if got:
            cfg["_img"] = got[0]
            credits.append(got[1])
        else:
            new = dict(VISUAL_DEFAULTS[cfg.get("fallback", "dial")])
            new["label"] = cfg.get("label", "")
            ep["beats"][i] = (say, new)
    ep["credits"] = credits
    print(f"      -> photos found: {len(credits)}", flush=True)


_PM = {}


def photo_layer(cfg, lt, p):
    if not _PM:
        big = Image.new("L", (GW * 3, GW * 3), 0)
        ImageDraw.Draw(big).rounded_rectangle([0, 0, GW * 3 - 1, GW * 3 - 1], radius=120, fill=255)
        _PM["m"] = big.resize((GW, GW), Image.Resampling.LANCZOS)
        _PM["r"] = Image.linear_gradient("L").resize((GW, GW)).point(lambda v: max(0, int((v - 170) * 1.6)))
    if "_big" not in cfg:
        B = int(GW * 1.35)
        cfg["_big"] = ImageOps.fit(cfg["_img"], (B, B), method=Image.Resampling.LANCZOS)
    big = cfg["_big"]
    B = big.width
    cw = int(B / ((1.0 + 0.2 * p) * 1.06))
    ox = int((B - cw) * (0.5 + 0.4 * (p - 0.5)))
    oy = int((B - cw) * 0.45)
    img = big.crop((ox, oy, ox + cw, oy + cw)).resize((GW, GW), Image.Resampling.BILINEAR)
    img = Image.blend(img, Image.new("RGB", (GW, GW), (64, 38, 14)), 0.13)
    img = Image.composite(Image.new("RGB", (GW, GW), (10, 6, 3)), img, _PM["r"])
    out = img.convert("RGBA")
    out.putalpha(_PM["m"])
    d = ImageDraw.Draw(out)
    d.rounded_rectangle([1, 1, GW - 2, GW - 2], radius=40, outline=GOLD, width=3)
    if cfg.get("label"):
        d.text((GW / 2, GW - 60), cfg["label"], font=font(34), fill=GOLD_L, anchor="mm")
    return out


def photo_frame(cfg, lt, dur):
    """Full-width real photo (never cropped to a square) over a blurred, darkened fill, slow push-in."""
    p = min(1.0, max(0.0, lt / max(dur, 0.1)))
    if "_fg" not in cfg:
        im = cfg["_img"]
        iw, ih = im.size
        bh = int(min(1040, max(760, W * ih / iw)))
        small = ImageOps.fit(im, (W // 6, H // 6), method=Image.Resampling.BILINEAR).filter(ImageFilter.GaussianBlur(6))
        fill = small.resize((W, H), Image.Resampling.BICUBIC)
        cfg["_fill"] = Image.blend(fill, Image.new("RGB", (W, H), (14, 9, 5)), 0.62)
        cfg["_fg"] = ImageOps.fit(im, (int(W * 1.3), int(bh * 1.3)), method=Image.Resampling.LANCZOS)
        cfg["_bh"] = bh
    fg, bh = cfg["_fg"], cfg["_bh"]
    z = 1.0 + 0.14 * p
    cw, ch = int(fg.width / (1.3 * z)), int(fg.height / (1.3 * z))
    ox = int((fg.width - cw) * (0.5 + 0.3 * (p - 0.5)))
    oy = int((fg.height - ch) * 0.5)
    img = fg.crop((ox, oy, ox + cw, oy + ch))
    if (cw, ch) != (W, bh):
        img = img.resize((W, bh), Image.Resampling.BILINEAR)
    img = Image.blend(img, Image.new("RGB", (W, bh), (64, 38, 14)), 0.08)
    frame = cfg["_fill"].copy()
    y0 = 800 - bh // 2
    frame.paste(img, (0, y0))
    d = ImageDraw.Draw(frame)
    d.line([(0, y0), (W, y0)], fill=(214, 168, 84), width=2)
    d.line([(0, y0 + bh), (W, y0 + bh)], fill=(214, 168, 84), width=2)
    if cfg.get("label"):
        d.text((W / 2, y0 + bh + 48), cfg["label"], font=font(34), fill=(246, 216, 144), anchor="mm",
               stroke_width=3, stroke_fill=(12, 8, 4))
    return frame


def local_photos():
    """Real photos you drop into a media/ folder in the repo (your own, or press images you have rights to)."""
    out = []
    for ext in ("jpg", "jpeg", "png", "webp"):
        for p in sorted(glob.glob(f"media/*.{ext}") + glob.glob(f"media/*.{ext.upper()}")):
            try:
                im = Image.open(p).convert("RGB")
                if im.width >= 600 and im.height >= 400:
                    out.append(im)
            except Exception:
                continue
    return out[:8]


def build_episode(ep_num, state):
    """Returns (episode, headline_used_or_None)."""
    if EPISODE_PICK.isdigit():
        return pick_episode(ep_num), None
    if TOPIC:
        ep = script_for(TOPIC, wiki_context(TOPIC) or TOPIC)
        if ep:
            return ep, None
        raise RuntimeError(f"Could not write a script for '{TOPIC}'. See the 'models API' lines above "
                           "(workflow needs 'models: read' permission).")
    else:
        tries = 0
        for item in fetch_headlines():
            if item["title"] in state["seen"]:
                continue
            tries += 1
            if tries > 4:
                break
            ep = script_for(item["title"], f"{item['title']}. {item['desc']}")
            if ep:
                return ep, item["title"]
        print("      -> no usable headline, using a library episode", flush=True)
    return pick_episode(ep_num), None


# ----------------------------------------------------------------- voice --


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
    last = None
    for v in (VOICE_NAME, "en-GB-RyanNeural", "en-US-GuyNeural"):
        try:
            return asyncio.run(_tts_one(text, path, v))
        except Exception as exc:
            last = exc
            print(f"      -> voice {v} failed ({exc})", flush=True)
    raise RuntimeError(f"All voices failed: {last}")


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
    """Voice each beat separately so visuals and captions line up exactly."""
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


def use_voice_file(episode):
    """Optional: a real human voice recording from the repo (single take, even captions)."""
    print(f"[2/5] Using repo voice file ({VOICE_FILE})...", flush=True)
    subprocess.run(["ffmpeg", "-y", "-i", VOICE_FILE, "-vn", "-c:a", "libmp3lame", "-b:a", "192k", "voice.mp3"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    total = get_duration("voice.mp3") + 0.8
    n = len(episode["beats"])
    lens = [len(t) for t, _ in episode["beats"]]
    starts, durs, words, cur = [], [], [], 0.0
    for t, ln in zip([b[0] for b in episode["beats"]], lens):
        d = (total - TAIL) * ln / sum(lens)
        starts.append(cur)
        durs.append(d)
        words.append([{"word": w["word"], "start": w["start"] + cur, "end": w["end"] + cur} for w in even_timings(t, d)])
        cur += d
    durs[-1] += TAIL
    return {"starts": starts, "durs": durs, "words": words, "total": cur + TAIL}


# ----------------------------------------------------------------- music --


def build_music(path, dur):
    """Soft warm pad + a very quiet watch tick. Drop a music.mp3 in the repo to override."""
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
            sig[m] += env * np.sin(2 * np.pi * f * t[m] + j) * (0.5 / (j + 1))
            sig[m] += env * np.sin(2 * np.pi * f * 1.004 * t[m] + 2 * j) * (0.3 / (j + 1))
    sig *= 0.22 * np.clip(t / 1.5, 0, 1) * np.clip((dur - t) / 1.5, 0, 1)
    rng = np.random.default_rng(7)
    for s in np.arange(0.5, dur - 1, 1.0):
        i0 = int(s * sr)
        L = int(0.02 * sr)
        burst = rng.standard_normal(L) * np.exp(-np.linspace(0, 9, L)) * 0.10
        sig[i0:i0 + L] += burst[: max(0, min(L, n - i0))]
    sig = np.clip(sig, -1, 1)
    pcm = (sig * 30000).astype("<i2")
    with wave.open(path, "w") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


# ----------------------------------------------------------------- fonts --
_FONTS = {}


def font(size, kind="head"):
    key = (int(size), kind)
    if key in _FONTS:
        return _FONTS[key]
    cands = []
    if kind == "head":
        cands += glob.glob("/usr/share/fonts/**/Montserrat-ExtraBold.*", recursive=True)
        cands += glob.glob("/usr/share/fonts/**/Montserrat-Bold.*", recursive=True)
        cands += ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
    else:
        cands += ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
                  "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"]
    for p in cands:
        if os.path.isfile(p):
            try:
                f = ImageFont.truetype(p, int(size))
                _FONTS[key] = f
                return f
            except Exception:
                continue
    f = ImageFont.load_default()
    _FONTS[key] = f
    return f


# -------------------------------------------------------------- graphics --
SS = 2          # supersampling for smooth vector edges
GW = 900        # graphic canvas (final px)
GOLD = (214, 168, 84, 255)
GOLD_D = (140, 98, 40, 255)
GOLD_L = (246, 216, 144, 255)
STEEL = (178, 184, 192, 255)
STEEL_D = (98, 104, 114, 255)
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
    """Point at radius r, angle a (radians, clockwise from 12 o'clock)."""
    return (cx + r * math.sin(a), cy - r * math.cos(a))


TC, GC = 0.24, 0.74  # tooth-centre / gap-centre fractions of one tooth pitch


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
    """Rotation for gear B (centre at direction phi from A) so its teeth interlock with A."""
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
    phiE, re_, ne = math.radians(20), 50, 10
    ex, ey = pt(cx_, cy_, rc + re_, phiE)
    angE = mesh_angle(angC, nc, phiE, ne)
    draw_gear(d, ax, ay, ra, na, angA)
    draw_gear(d, bx, by, rb, nb, angB)
    draw_gear(d, cx_, cy_, rc, nc, angC)
    draw_gear(d, ex, ey, re_, ne, angE)
    label(d, cfg.get("label", ""))


def vis_balance(d, lt, p, cfg):
    cx, cy = 450, 440
    amp = 1.15
    osc = amp * math.sin(2 * math.pi * 0.9 * lt)
    # swing arc + marker
    deg = math.degrees(amp)
    d.arc([(cx - 305) * SS, (cy - 305) * SS, (cx + 305) * SS, (cy + 305) * SS],
          start=-90 - deg, end=-90 + deg, fill=(214, 168, 84, 120), width=3 * SS)
    mx, my = pt(cx, cy, 305, osc)
    circ(d, mx, my, 9, fill=AMBER)
    # hairspring
    N, turns = 420, 8.5
    pts = []
    for i in range(N):
        f = i / (N - 1)
        r = 28 + 132 * f
        a = f * turns * 2 * math.pi + osc * (1 - f)
        pts.append(pt(cx, cy, r, a))
    line(d, pts, STEEL, 4)
    # wheel
    circ(d, cx, cy, 250, outline=GOLD, w=30)
    circ(d, cx, cy, 236, outline=GOLD_D, w=3)
    for k in range(3):
        a = osc + k * 2 * math.pi / 3
        line(d, [pt(cx, cy, 30, a), pt(cx, cy, 236, a)], GOLD_D, 20)
    for k in range(12):
        x, y = pt(cx, cy, 250, osc + k * math.pi / 6)
        circ(d, x, y, 9, fill=GOLD_L)
    circ(d, cx, cy, 44, fill=GOLD)
    circ(d, cx, cy, 16, fill=DARK)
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


def draw_watch(layer, cx, cy, R, minutes, sec_deg=None, bezel_deg=None, frame=None, pulse=0.0):
    d = ImageDraw.Draw(layer)
    if bezel_deg is not None:
        circ(d, cx, cy, R * 1.20, fill=(30, 23, 15, 255), outline=GOLD_D, w=5)
        for i in range(60):
            a = math.radians(bezel_deg + i * 6)
            big = i % 5 == 0
            r0 = R * (1.04 if big else 1.10)
            line(d, [pt(cx, cy, r0, a), pt(cx, cy, R * 1.17, a)], GOLD_L if big else GOLD, 5 if big else 2.5)
        a0 = math.radians(bezel_deg)
        tx, ty = pt(cx, cy, R * 1.10, a0)
        circ(d, tx, ty, 11, fill=AMBER)
    else:
        circ(d, cx, cy, R * 1.08, fill=GOLD_D)
        circ(d, cx, cy, R * 1.04, fill=GOLD)
    circ(d, cx, cy, R, fill=(26, 19, 12, 255), outline=GOLD_D, w=3)
    circ(d, cx, cy, R * 0.97, outline=(70, 52, 28, 255), w=2)
    for i in range(60):
        a = math.radians(i * 6)
        if i % 5:
            line(d, [pt(cx, cy, R * 0.90, a), pt(cx, cy, R * 0.94, a)], (150, 112, 52, 255), 2)
    for i in range(12):
        a = math.radians(i * 30)
        line(d, [pt(cx, cy, R * 0.76, a), pt(cx, cy, R * 0.93, a)], GOLD_L, R * 0.04 if i % 3 == 0 else R * 0.026)
    text(d, cx, cy - R * 0.46, "CHRONO", R * 0.095, GOLD, "serif")
    text(d, cx, cy - R * 0.34, "ARCHIVE", R * 0.050, (170, 128, 62, 255), "serif")
    m = minutes
    ha = math.radians(m * 0.5)
    ma = math.radians((m % 60) * 6)
    if frame:
        ov = Image.new("RGBA", layer.size, (0, 0, 0, 0))
        od = ImageDraw.Draw(ov)
        if frame == "wedge":
            tipH, tipM = pt(cx, cy, R * 0.50, ha), pt(cx, cy, R * 0.76, ma)
            poly(od, [(cx, cy), tipH, tipM], (255, 196, 84, 70 + int(30 * pulse)))
        bx, by = cx, cy - R * 0.41
        circ(od, bx, by, R * 0.30, outline=(255, 214, 120, 120 + int(110 * pulse)), w=4)
        layer.alpha_composite(ov)
        d = ImageDraw.Draw(layer)
    hand(d, cx, cy, ha, R * 0.50, R * 0.085, R * 0.10, GOLD_L, GOLD_D)
    hand(d, cx, cy, ma, R * 0.76, R * 0.060, R * 0.10, GOLD_L, GOLD_D)
    if sec_deg is not None:
        sa = math.radians(sec_deg)
        line(d, [pt(cx, cy, -R * 0.20, sa), pt(cx, cy, R * 0.86, sa)], (236, 96, 56, 255), 4)
        x, y = pt(cx, cy, -R * 0.14, sa)
        circ(d, x, y, R * 0.028, fill=(236, 96, 56, 255))
    circ(d, cx, cy, R * 0.045, fill=GOLD)
    circ(d, cx, cy, R * 0.018, fill=DARK)


def vis_dial(layer, lt, p, cfg):
    d = ImageDraw.Draw(layer)
    t0, t1 = cfg.get("t0", 600), cfg.get("t1", 610)
    minutes = t0 + (t1 - t0) * ease(p * 1.4)
    mode = cfg.get("sec", "none")
    sec = None
    if mode == "tick":
        f = lt % 1.0
        q = min(1.0, f * 9)
        sec = (math.floor(lt) + 1 - (1 - q) ** 3) * 6 + 0.0
        sec = (math.floor(lt) + (1 - (1 - q) ** 3)) * 6
    elif mode == "sweep":
        sec = lt * 6.0 + 30
    draw_watch(layer, 450, 440, 300, minutes, sec_deg=sec, frame=cfg.get("frame"),
               pulse=0.5 + 0.5 * math.sin(lt * 4))
    d = ImageDraw.Draw(layer)
    label(d, cfg.get("label", ""))


def vis_bezel(layer, lt, p, cfg):
    mode = cfg.get("mode", "ccw")
    base = 0.0
    if mode == "ccw":
        target = -96.0 * ease(p * 1.15)
        ang = round(target / 6.0) * 6.0
    else:  # try to push it clockwise: it nudges and snaps back
        base = -60.0
        cyc = (lt * 0.9) % 1.0
        push = 4.0 * math.sin(min(1.0, cyc / 0.5) * math.pi) if cyc < 0.5 else 0.0
        shake = 1.2 * math.sin(lt * 40) * (1 if cyc < 0.5 else 0)
        ang = base + push + shake
    minutes = 600 + 12 * p
    draw_watch(layer, 450, 440, 270, minutes, bezel_deg=ang)
    d = ImageDraw.Draw(layer)
    # direction arrow (counter-clockwise) outside the bezel
    cx, cy, r = 450, 440, 372
    col = (236, 96, 56, 255) if mode == "block" else AMBER
    if mode == "ccw":
        a_start, a_end = math.radians(-20), math.radians(-70)
        pts = [pt(cx, cy, r, a_start + (a_end - a_start) * j / 20) for j in range(21)]
        line(d, pts, col, 7)
        ex, ey = pts[-1]
        ta = a_end - math.radians(8)
        poly(d, [pt(cx, cy, r, ta - 0.05), pt(cx, cy, r + 20, a_end + 0.02), pt(cx, cy, r - 20, a_end + 0.02)], col)
    else:
        x0, y0, s = 450, 440, 372
        for sgn in (-1, 1):
            pass
        a1, a2 = math.radians(25), math.radians(75)
        pts = [pt(cx, cy, r, a1 + (a2 - a1) * j / 20) for j in range(21)]
        line(d, pts, col, 7)
        mx, my = pt(cx, cy, r, math.radians(50))
        line(d, [(mx - 20, my - 20), (mx + 20, my + 20)], col, 9)
        line(d, [(mx - 20, my + 20), (mx + 20, my - 20)], col, 9)
    label(d, cfg.get("label", ""))


def vis_jewel(layer, lt, p, cfg):
    d = ImageDraw.Draw(layer)
    cx, cy = 450, 430
    ang = lt * 1.1
    draw_gear(d, cx, cy, 340, 54, ang, holes=False)
    circ(d, cx, cy, 255, fill=(26, 19, 12, 255))  # cut-away window onto the bearing
    circ(d, cx, cy, 255, outline=GOLD, w=8)
    circ(d, cx, cy, 190, fill=GOLD_D)
    circ(d, cx, cy, 168, fill=RUBY)
    for k in range(8):  # facets
        a = k * math.pi / 4 + 0.2
        line(d, [pt(cx, cy, 60, a), pt(cx, cy, 166, a)], (200, 50, 66, 255), 3)
    circ(d, cx, cy, 166, outline=RUBY_L, w=4)
    sh = 0.5 + 0.5 * math.sin(lt * 2.2)
    circ(d, cx - 62, cy - 70, 22 + 4 * sh, fill=(255, 150, 160, 160))
    circ(d, cx, cy, 70, fill=(40, 8, 14, 255))
    ov = Image.new("RGBA", layer.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    circ(od, cx, cy, 62 + 3 * sh, fill=(255, 190, 70, 90))
    layer.alpha_composite(ov)
    d = ImageDraw.Draw(layer)
    circ(d, cx, cy, 44, fill=STEEL, outline=STEEL_D, w=3)
    x, y = pt(cx, cy, 30, ang * 3)
    circ(d, x, y, 6, fill=STEEL_D)
    # callouts
    for (tx, ty, s, ax_, ay_) in ((130, 120, "SYNTHETIC RUBY", cx - 95, cy - 100),
                                  (770, 120, "STEEL PIVOT", cx + 30, cy - 30),
                                  (770, 770, "TINY DROP OF OIL", cx + 50, cy + 45)):
        line(d, [(ax_, ay_), (tx + (60 if tx < 450 else -60), ty + (28 if ty < 450 else -28))], GOLD_L, 2.5)
        text(d, tx, ty, s, 26, GOLD_L)
    label(d, cfg.get("label", ""))


def vis_spring(layer, lt, p, cfg):
    d = ImageDraw.Draw(layer)
    cx, cy = 450, 430
    wind = cfg.get("dir", "wind") == "wind"
    turns = 3.0 + 6.5 * ease(p * 1.1) if wind else 9.0 - 6.0 * ease(p)
    circ(d, cx, cy, 300, fill=(26, 19, 12, 255), outline=GOLD, w=20)
    N = 520
    pts = []
    rot = (p * 2.2 if wind else -p * 1.6)
    for i in range(N):
        f = i / (N - 1)
        r = 42 + 220 * f
        a = f * turns * 2 * math.pi + rot
        pts.append(pt(cx, cy, r, a))
    line(d, pts, STEEL, 11)
    circ(d, cx, cy, 44, fill=GOLD)
    circ(d, cx, cy, 16, fill=DARK)
    x, y = pt(cx, cy, 262, turns * 2 * math.pi + rot)
    circ(d, x, y, 14, fill=AMBER)
    label(d, cfg.get("label", ""))


VISUALS = {"balance": vis_balance, "gears": vis_gears, "dial": vis_dial,
           "bezel": vis_bezel, "jewel": vis_jewel, "spring": vis_spring}


def render_visual(cfg, lt, dur):
    layer = Image.new("RGBA", (GW * SS, GW * SS), (0, 0, 0, 0))
    p = min(1.0, max(0.0, lt / max(dur, 0.1)))
    if cfg["v"] == "photo":
        return photo_layer(cfg, lt, p)
    fn = VISUALS[cfg["v"]]
    if cfg["v"] in ("gears", "balance"):
        fn(ImageDraw.Draw(layer), lt, p, cfg)
    else:
        fn(layer, lt, p, cfg)
    return layer.reduce(SS)


# ------------------------------------------------------------ compositing --


def build_background():
    ys = np.linspace(0, 1, H, dtype=np.float32)[:, None]
    xs = np.linspace(0, 1, W, dtype=np.float32)[None, :]
    top = np.array([34, 24, 14], np.float32)
    bot = np.array([9, 6, 3], np.float32)
    base = (top[None, None, :] * (1 - ys[:, :, None]) + bot[None, None, :] * ys[:, :, None])
    base = np.broadcast_to(base, (H, W, 3)).copy()
    gy, gx = (ys * H - 800) / 700.0, (xs * W - 540) / 700.0
    glow = np.exp(-(gx ** 2 + gy ** 2) * 2.0)
    base += glow[:, :, None] * np.array([118, 76, 30], np.float32)[None, None, :] * 0.55
    vy, vx = (ys - 0.5) * 2, (xs - 0.5) * 2
    vig = 1 - 0.38 * np.clip(vx ** 2 * 0.7 + vy ** 2 * 0.9, 0, 1.4)
    base *= vig[:, :, None]
    return Image.fromarray(np.clip(base, 0, 255).astype(np.uint8), "RGB")


def draw_caption(draw, chunk, t):
    words = [w["word"] for w in chunk]
    cur = max(i for i, w in enumerate(chunk) if w["start"] <= t) if any(w["start"] <= t for w in chunk) else 0
    size = 70
    while size > 40:
        f = font(size)
        total = sum(f.getlength(w + " ") for w in words) - f.getlength(" ")
        if total <= 900:
            break
        size -= 4
    f = font(size)
    total = sum(f.getlength(w + " ") for w in words) - f.getlength(" ")
    x = W / 2 - total / 2
    y = 1450
    for i, w in enumerate(words):
        col = (240, 196, 98) if i == cur else (252, 247, 238)
        draw.text((x, y), w, font=f, fill=col, anchor="lm", stroke_width=7, stroke_fill=(12, 8, 4))
        x += f.getlength(w + " ")


def make_chunks(words):
    chunks, cur, chars = [], [], 0
    for w in words:
        if cur and (len(cur) >= 4 or chars + len(w) > 22):
            chunks.append(cur)
            cur, chars = [], 0
        cur.append(w)
        chars += len(w) + 1
        if w["word"].endswith((".", "?", "!")):
            chunks.append(cur)
            cur, chars = [], 0
    if cur:
        chunks.append(cur)
    return [{"words": c, "start": c[0]["start"], "end": c[-1]["end"] + 0.14} for c in chunks]


def render_reel(episode, ep_num, vo, out_mp4="reel.mp4"):
    print("[3/5] Rendering animated explainer...", flush=True)
    total = vo["total"]
    total_frames = int(total * FPS)
    beats = episode["beats"]
    all_words = [w for ws in vo["words"] for w in ws]
    chunks = make_chunks(all_words)
    last_word_end = all_words[-1]["end"] if all_words else total

    music = "music.mp3" if os.path.isfile("music.mp3") else None
    bg = build_background()
    badge = f"EP. {ep_num}  |  {episode['tag']}"
    base = ["ffmpeg", "-y", "-f", "rawvideo", "-vcodec", "rawvideo", "-pix_fmt", "rgb24",
            "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-", "-i", "voice.mp3"]
    if music:
        base += ["-stream_loop", "-1", "-i", music]
        fc = ("[1:a]loudnorm=I=-16:TP=-1.5:LRA=11[v];"
              f"[2:a]volume=0.12,afade=t=in:d=1.2,afade=t=out:st={max(0.0, total - 1.8):.2f}:d=1.8[m];"
              "[v][m]amix=inputs=2:duration=first:normalize=0[aout]")
    else:
        fc = "[1:a]loudnorm=I=-16:TP=-1.5:LRA=11[aout]"
    cmd = base + [
        "-filter_complex", fc,
        "-map", "0:v", "-map", "[aout]",
        "-c:v", "libx264", "-preset", "medium", "-b:v", "6M", "-maxrate", "8M", "-bufsize", "12M",
        "-profile:v", "high", "-g", "60", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart", "-c:a", "aac", "-b:a", "192k", "-ar", "44100",
        "-t", f"{total:.2f}", out_mp4]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=open("ffmpeg.log", "w"))

    bi = 0
    for idx in range(total_frames):
        t = idx / FPS
        while bi < len(beats) - 1 and t >= vo["starts"][bi + 1]:
            bi += 1
        cfg = beats[bi][1]
        lt = t - vo["starts"][bi]
        dur = vo["durs"][bi]

        fade = (min(1.0, lt / 0.25, max(0.0, (dur - lt) / 0.2)) if bi < len(beats) - 1
                else min(1.0, lt / 0.25))
        if cfg["v"] == "photo":
            frame = photo_frame(cfg, lt, dur)
            if fade < 0.999:
                frame = Image.blend(bg, frame, fade)
        else:
            layer = render_visual(cfg, lt, dur)
            zoom = 1.0 + 0.06 * (lt / max(dur, 0.1))
            if zoom > 1.001:
                z = int(GW * zoom)
                layer = layer.resize((z, z), Image.Resampling.BILINEAR)
                o = (z - GW) // 2
                layer = layer.crop((o, o, o + GW, o + GW))
            layer = layer.resize((W, W), Image.Resampling.LANCZOS)
            if fade < 0.999:
                layer.putalpha(layer.getchannel("A").point(lambda v, k=fade: int(v * k)))
            frame = bg.copy()
            frame.paste(layer, (0, 250), layer)
        draw = ImageDraw.Draw(frame)

        f_badge = font(30)
        draw.text((W / 2, 190), badge, font=f_badge, fill=(222, 176, 88), anchor="mm",
                  stroke_width=3, stroke_fill=(12, 8, 4))

        if t <= last_word_end + 0.3:
            active = next((c for c in chunks if c["start"] - 0.02 <= t <= c["end"]), None)
            if active:
                draw_caption(draw, active["words"], t)
        else:
            k = min(1.0, (t - last_word_end - 0.3) / 0.5)
            c1 = tuple(int(v * k) for v in (240, 196, 98))
            c2 = tuple(int(v * k) for v in (230, 222, 206))
            draw.text((W / 2, 1420), BRAND_NAME, font=font(56), fill=c1, anchor="mm",
                      stroke_width=5, stroke_fill=(12, 8, 4))
            draw.text((W / 2, 1500), f"Follow for Episode {ep_num + 1}", font=font(36), fill=c2, anchor="mm",
                      stroke_width=4, stroke_fill=(12, 8, 4))

        proc.stdin.write(frame.tobytes())

    proc.stdin.close()
    rc = proc.wait()
    if rc != 0 or not os.path.isfile(out_mp4) or os.path.getsize(out_mp4) < 10000:
        raise RuntimeError(f"FFmpeg render failed (rc={rc})")
    print(f"      -> Rendered {out_mp4} ({os.path.getsize(out_mp4) / (1024 * 1024):.2f} MB, {total:.1f}s)", flush=True)


# --------------------------------------------------------------- publish --


def publish_reel_direct(video_path, caption):
    import requests
    print("[4/5] Uploading directly to Meta via Resumable Upload...", flush=True)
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
    episode, seen_title = build_episode(ep_num, state)
    print(f"[1/5] Episode {ep_num}: {episode['title']}", flush=True)
    attach_photos(episode)

    if VOICE_FILE and os.path.isfile(VOICE_FILE):
        vo = use_voice_file(episode)
    else:
        vo = build_voice(episode, "voice.mp3")
    render_reel(episode, ep_num, vo, "reel.mp4")

    hook = episode["beats"][0][0]
    extra = episode.get("caption") or f"Episode {ep_num}: {episode['title']}. One watch explainer at a time, no jargon."
    cred = episode.get("credits") or []
    credit_line = ("Photos: " + "; ".join(cred) + "\n\n") if cred else ""
    caption = f"{hook}\n\n{extra}\n\n{credit_line}{BRAND_NAME} ({HANDLE})\n{HASHTAGS}"
    if DRY_RUN:
        print("DRY RUN: skipping upload.\n" + caption, flush=True)
        return
    publish_reel_direct("reel.mp4", caption)
    save_state(ep_num, state["seen"] + ([seen_title] if seen_title else []))


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"FAILED: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
