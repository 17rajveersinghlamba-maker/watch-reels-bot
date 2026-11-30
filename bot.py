#!/usr/bin/env python3
"""THE CHRONO ARCHIVE - watch explainer Reel bot (v2).

Pipeline (all $0, no paid APIs):
  hand-written episode bank  ->  edge-tts voice + word timings
  -> real watch photos from Wikimedia Commons (full-bleed, warm grade, slow pan/zoom)
  -> word-by-word captions, title card, ticking sound bed, crossfades
  -> H.264/AAC 1080x1920 MP4  ->  Instagram Reels (resumable upload)

Needs: ffmpeg, pillow, numpy, requests, edge-tts.  IG_USER_ID + IG_TOKEN only to post.
"""
import asyncio, html, json, math, os, random, re, subprocess, sys, tempfile, time, wave
from pathlib import Path

import numpy as np
import requests
from PIL import Image, ImageDraw, ImageFont, ImageOps
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

# ----------------------------------------------------------------------------- config
W, H, FPS = 1080, 1920, 30
IG_USER_ID = os.getenv("IG_USER_ID", "").strip()
IG_TOKEN = os.getenv("IG_TOKEN", "").strip()
GEMINI_KEY = os.getenv("GEMINI_KEY", "").strip()          # optional: only for custom TOPIC
GH_TOKEN = os.getenv("GH_MODELS_TOKEN", "").strip()        # optional: only for custom TOPIC
VOICE = os.getenv("VOICE_NAME", "").strip() or "en-US-AndrewMultilingualNeural"
VOICE_FALLBACKS = ["en-GB-RyanNeural", "en-US-GuyNeural", "en-US-AndrewNeural", "en-US-ChristopherNeural"]
RATE = os.getenv("VOICE_RATE", "-3%")
DRY_RUN = os.getenv("DRY_RUN", "").lower() in ("1", "true", "yes")
OUT_MP4 = Path(os.getenv("OUTPUT_PATH", "output_reel.mp4"))
EP_BASE = int(os.getenv("EP_BASE", "0") or 0)              # shift numbering if you posted before this bot
EP_OFFSET = int(os.getenv("EP_OFFSET", "0") or 0)          # used by dry-run batches
MIN_REAL_PHOTOS = int(os.getenv("MIN_REAL_PHOTOS", "4") or 4)
HANDLE = "@chrono_archivist"

GOLD = (222, 184, 106)
CREAM = (246, 241, 230)
XF = 0.40      # crossfade seconds between shots
GAP = 0.30     # pause after each scene's narration
KB = 1.25      # Ken-Burns headroom on the prepared photo

API = "https://commons.wikimedia.org/w/api.php"
UA = "ChronoArchiveBot/2.0 (https://github.com/17rajveersinghlamba-maker/watch-reels-bot)"

# ----------------------------------------------------------------------------- episodes
# Hand-written, fact-checked. "q" = two Wikimedia Commons search queries (one per shot).
EPISODES = [
    {"title": "The Quartz Crisis", "tags": "#quartzcrisis #seiko #swisswatches #horology #watchhistory",
     "scenes": [
        {"say": "Christmas Day, nineteen sixty nine. Seiko puts a quartz watch on sale in Tokyo, and Swiss watchmaking never feels safe again.", "q": ["Seiko Quartz Astron", "vintage Seiko watch"]},
        {"say": "It stayed accurate to within seconds a month, with no winding at all. A tiny crystal had just embarrassed the best balance wheels in the world.", "q": ["quartz crystal oscillator", "watch balance wheel"]},
        {"say": "By the early eighties, Switzerland had lost roughly two thirds of its watchmaking jobs. Famous names closed, or sold for almost nothing.", "q": ["Swiss watch factory", "watchmaker workshop"]},
        {"say": "Then a plastic watch called Swatch, and a consultant named Nicolas Hayek, pulled the industry back. And mechanical watches returned, as luxury instead of necessity.", "q": ["Swatch watch", "mechanical watch movement"]},
     ]},
    {"title": "The Co-Axial Escapement", "tags": "#georgedaniels #omega #coaxial #watchmaking #horology",
     "scenes": [
        {"say": "Every mechanical watch hides a flaw. The part that pushes the balance wheel, the escapement, slides metal against metal, and needs oil to survive.", "q": ["lever escapement watch", "watch escapement"]},
        {"say": "In nineteen seventy four, a British watchmaker named George Daniels designed an answer. His co-axial escapement pushes with a radial impulse, so there is far less sliding friction.", "q": ["George Daniels watchmaker", "co-axial escapement"]},
        {"say": "Daniels built his watches almost entirely by hand, alone, on the Isle of Man. The industry admired the idea, and mostly ignored it for decades.", "q": ["Isle of Man", "watchmaker workbench"]},
        {"say": "In nineteen ninety nine, Omega finally put it into production. Today it sits inside watches sold around the world, because one man refused to accept friction.", "q": ["Omega Seamaster", "Omega watch movement"]},
     ]},
    {"title": "The Moonwatch", "tags": "#omegaspeedmaster #moonwatch #apollo #nasa #watchhistory",
     "scenes": [
        {"say": "Nineteen sixty four. NASA needs a watch that survives space, so it quietly buys chronographs off the shelf from several brands. Then it tries to destroy them.", "q": ["NASA Apollo astronaut", "chronograph watch"]},
        {"say": "Extreme heat. Deep cold. Vacuum, shock, vibration, and noise. One by one, the contenders failed. Only the Omega Speedmaster kept running.", "q": ["Omega Speedmaster", "vacuum chamber test"]},
        {"say": "On Apollo thirteen, with the spacecraft crippled, the crew timed a critical fourteen second engine burn by hand, using a Speedmaster.", "q": ["Apollo 13", "Omega Speedmaster Professional"]},
        {"say": "In nineteen sixty nine, Buzz Aldrin wore one on the Moon. It is still called the Moonwatch, and it was designed for racing, not for space.", "q": ["Buzz Aldrin Moon", "Omega Speedmaster moonwatch"]},
     ]},
    {"title": "Why The Tourbillon Exists", "tags": "#tourbillon #breguet #haute horlogerie #watchmaking #horology",
     "scenes": [
        {"say": "A tourbillon is a tiny cage that spins a watch's heart in circles. It looks like pure showing off. It started as an engineering fix.", "q": ["tourbillon watch", "tourbillon movement"]},
        {"say": "Pocket watches spent hours upright in a pocket, and gravity dragged on the balance wheel. So the watch ran fast or slow depending on its angle.", "q": ["pocket watch movement", "balance wheel escapement"]},
        {"say": "In eighteen oh one, Abraham Louis Breguet patented a rotating cage, usually turning once a minute, so the errors cancel out. Gravity gets averaged away.", "q": ["Abraham-Louis Breguet", "Breguet pocket watch"]},
        {"say": "A wristwatch moves all day, so the fix barely matters now. But watchmakers still build tourbillons by hand, because making one proves they can.", "q": ["tourbillon wristwatch", "watchmaker assembling movement"]},
     ]},
    {"title": "The Watch That Would Not Break", "tags": "#gshock #casio #kikuibe #watchhistory #horology",
     "scenes": [
        {"say": "Nineteen eighty one. A Casio engineer named Kikuo Ibe sets himself an impossible goal. A watch that never breaks, no matter how hard it is dropped.", "q": ["Casio G-Shock", "Casio digital watch"]},
        {"say": "Prototype after prototype shattered. By his own account he had built around two hundred, and the project was nicknamed Tough.", "q": ["Casio watch 1983", "watch prototype"]},
        {"say": "The breakthrough came watching a child bounce a ball in a park. A ball is hollow, so it floats on air. So he made the watch's module float inside its case.", "q": ["rubber ball bouncing", "G-Shock DW-5600"]},
        {"say": "In nineteen eighty three, the first G-Shock launched. Ten year battery, ten bar water resistance, ten meter drop proof. Almost nobody believed it.", "q": ["Casio G-Shock watch", "Casio DW-5000"]},
     ]},
    {"title": "The Paul Newman Daytona", "tags": "#paulnewman #rolexdaytona #rolex #vintagewatches #horology",
     "scenes": [
        {"say": "In nineteen sixty eight, actress Joanne Woodward gave her husband a Rolex Daytona, and had three words engraved on the back. Drive carefully, me.", "q": ["Paul Newman", "Rolex Daytona"]},
        {"say": "Paul Newman, film star and racing driver, wore it for years. The dial had an unusual art deco style that collectors would later nickname after him.", "q": ["Rolex Daytona 6239", "Rolex Cosmograph"]},
        {"say": "At the time, those dials were considered odd, and they sold slowly. The watch that looked strange in the sixties became one of the most wanted on Earth.", "q": ["Rolex chronograph", "vintage Rolex watch"]},
        {"say": "In twenty seventeen, his own watch sold at auction in New York for seventeen point eight million dollars, a record for any wristwatch at that time.", "q": ["Phillips auction house", "Rolex Daytona Paul Newman"]},
     ]},
    {"title": "28,800 Beats An Hour", "tags": "#mechanicalwatch #hairspring #watchmovement #horology #watchfacts",
     "scenes": [
        {"say": "The tick you hear from a mechanical watch is a tiny collision. Inside, a wheel is stopped and released, again, and again, and again.", "q": ["mechanical watch movement", "watch escape wheel"]},
        {"say": "A classic movement beats twenty eight thousand eight hundred times an hour. That is eight beats every second, every day, for years.", "q": ["watch balance wheel", "automatic watch movement"]},
        {"say": "That is almost seven hundred thousand beats in a day. A hairspring, thinner than a human hair, controls every single one of them.", "q": ["hairspring", "watch hairspring balance"]},
        {"say": "In a year, that adds up to more than two hundred and fifty million beats. And the watch on your wrist just keeps counting.", "q": ["watch caseback movement", "skeleton watch"]},
     ]},
    {"title": "The Carpenter Who Beat The Sea", "tags": "#johnharrison #longitude #marinechronometer #watchhistory #horology",
     "scenes": [
        {"say": "Seventeen fourteen. British ships keep getting lost at sea, because nobody can measure longitude. Parliament offers a fortune to anyone who can solve it.", "q": ["Royal Observatory Greenwich", "18th century ship at sea"]},
        {"say": "The answer was a clock that keeps perfect time through storms, heat, and salt air. Astronomers said it was impossible. A carpenter named John Harrison disagreed.", "q": ["John Harrison", "Harrison H1 chronometer"]},
        {"say": "His fourth attempt, H four, looked like an oversized pocket watch. On an eighty one day voyage to Jamaica, it lost just five seconds.", "q": ["Harrison H4", "marine chronometer"]},
        {"say": "It took years of arguments, and an appeal to King George the Third, before Harrison got paid. But the marine chronometer had changed navigation forever.", "q": ["marine chronometer", "Greenwich chronometer"]},
     ]},
    {"title": "The Graves Supercomplication", "tags": "#patekphilippe #gravessupercomplication #grandcomplication #watchhistory #horology",
     "scenes": [
        {"say": "A New York banker named Henry Graves wanted the most complicated watch ever made. He gave Patek Philippe almost no limits, and years to build it.", "q": ["Patek Philippe pocket watch", "Henry Graves"]},
        {"say": "It took eight years. Delivered in nineteen thirty three, it had twenty four complications, including a perpetual calendar, a minute repeater, and a map of the night sky over Manhattan.", "q": ["Patek Philippe Calatrava", "perpetual calendar watch"]},
        {"say": "Graves was locked in a rivalry with the car maker James Ward Packard, who owned an earlier Patek masterpiece. The Supercomplication was built to beat it.", "q": ["Packard automobile", "antique pocket watch"]},
        {"say": "It stayed the most complicated watch in the world for more than fifty years. In twenty fourteen, it sold in Geneva for twenty four million dollars.", "q": ["Sotheby's Geneva", "Patek Philippe movement"]},
     ]},
    {"title": "The Swimmer And The Oyster", "tags": "#rolexoyster #rolex #mercedesgleitze #watchhistory #horology",
     "scenes": [
        {"say": "Nineteen twenty six. Watches fear water, dust, and sweat. So Rolex releases the Oyster, a wristwatch with a case that screws shut, like a vault.", "q": ["Rolex Oyster", "vintage Rolex"]},
        {"say": "Then it needed proof. In nineteen twenty seven, a young English swimmer named Mercedes Gleitze took on the English Channel, wearing an Oyster around her neck.", "q": ["Mercedes Gleitze", "English Channel swimming"]},
        {"say": "She swam for over ten hours in freezing water. When she came out, the watch was still running, and Rolex put it on the front page of a London newspaper.", "q": ["English Channel waves", "vintage newspaper"]},
        {"say": "It was one of the first great marketing stunts in watch history. And it started a legend, the idea that a Rolex survives anything.", "q": ["Rolex Submariner", "Rolex watch"]},
     ]},
    {"title": "A Thousand Hours", "tags": "#jaegerlecoultre #mastercontrol #watchtesting #watchmaking #horology",
     "scenes": [
        {"say": "At Jaeger LeCoultre, there is a rule. Before a Master Control watch reaches you, it has to survive a thousand hours of testing.", "q": ["Jaeger-LeCoultre Master Control", "Jaeger-LeCoultre"]},
        {"say": "That is almost six weeks, around the clock. The watch is tested in different positions and at different temperatures, to see how it behaves in real life.", "q": ["watch testing", "Jaeger-LeCoultre movement"]},
        {"say": "JLC builds almost everything under one roof in the Vallee de Joux. So when something fails a test, they know exactly who to blame.", "q": ["Vallee de Joux", "watchmaker workshop"]},
        {"say": "It is a promise you cannot see on the dial. The watch has already lived a small life before it ever meets yours.", "q": ["Jaeger-LeCoultre Master Ultra Thin", "wristwatch dial"]},
     ]},
]

GENERIC_QUERIES = ["mechanical watch movement", "watch balance wheel", "chronograph wristwatch dial",
                   "luxury wristwatch", "pocket watch movement", "watchmaker", "antique pocket watch",
                   "automatic watch movement", "wristwatch"]
BAD_TITLE = re.compile(r"(logo|diagram|\bmap\b|poster|stamp|\bflag\b|icon|drawing|patent|schematic|\.svg|screenshot|comic|"
                       r"advert|brochure|catalog|catalogue|\.pdf|\.tif|scan|certificate|\bgraph\b|chart)", re.I)

# ----------------------------------------------------------------------------- http
def make_session() -> requests.Session:
    s = requests.Session()
    s.headers.update({"User-Agent": UA})
    retry = Retry(total=4, backoff_factor=1.5, status_forcelist=(429, 500, 502, 503, 504),
                  allowed_methods=("GET",), respect_retry_after_header=True)
    s.mount("https://", HTTPAdapter(max_retries=retry))
    return s


SESSION = make_session()


def log(*a):
    print(*a, flush=True)


# ----------------------------------------------------------------------------- optional AI script (custom TOPIC only)
def ask_ai(prompt: str):
    if GEMINI_KEY:
        for m in ("gemini-2.5-flash", "gemini-2.0-flash"):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent",
                    params={"key": GEMINI_KEY},
                    json={"contents": [{"parts": [{"text": prompt}]}],
                          "generationConfig": {"responseMimeType": "application/json"}},
                    timeout=40)
                if r.ok:
                    txt = r.json()["candidates"][0]["content"]["parts"][0]["text"]
                    return json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
            except Exception as e:
                log("gemini failed:", e)
    if GH_TOKEN:
        for m in ("openai/gpt-4o-mini", "openai/gpt-4.1-mini"):
            try:
                r = requests.post(
                    "https://models.github.ai/inference/chat/completions",
                    headers={"Authorization": f"Bearer {GH_TOKEN}", "Content-Type": "application/json"},
                    json={"model": m, "messages": [{"role": "user", "content": prompt}]}, timeout=40)
                if r.ok:
                    txt = r.json()["choices"][0]["message"]["content"]
                    return json.loads(txt[txt.find("{"): txt.rfind("}") + 1])
            except Exception as e:
                log("github models failed:", e)
    return None


def custom_episode(topic: str) -> dict:
    prompt = f"""Write a punchy 4-scene Instagram Reel script (about 95 words total) about: "{topic}".
Rules: only well-established facts, no invented numbers, write numbers as words, no hyphens, no emojis,
warm human documentary voice, strong hook in the first sentence. Each scene is two short sentences.
Give each scene two Wikimedia Commons photo search queries (specific real watches, people or places).
Return ONLY JSON: {{"scenes":[{{"say":"...","q":["...","..."]}}, ...4 items]}}"""
    data = ask_ai(prompt)
    scenes = []
    if isinstance(data, dict) and isinstance(data.get("scenes"), list):
        for sc in data["scenes"][:4]:
            say = str(sc.get("say") or sc.get("narration") or "").strip()
            q = sc.get("q") or sc.get("query") or []
            q = [q] if isinstance(q, str) else [str(x) for x in q]
            if say:
                scenes.append({"say": say, "q": (q + GENERIC_QUERIES)[:2]})
    if len(scenes) < 3:
        raise RuntimeError("Custom TOPIC needs GEMINI_KEY or GH_MODELS_TOKEN to write a script.")
    return {"title": topic, "tags": "#horology #watches #watchmaking #watchhistory", "scenes": scenes}


# ----------------------------------------------------------------------------- fonts
def find_font(kind: str, size: int):
    sans = ["/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"]
    serif = ["/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
             "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
             "/usr/share/fonts/truetype/liberation2/LiberationSerif-Bold.ttf"]
    for fp in (serif if kind == "serif" else sans) + sans:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size)
            except OSError:
                pass
    try:
        return ImageFont.load_default(size)
    except TypeError:
        return ImageFont.load_default()


# ----------------------------------------------------------------------------- photos
def _strip(s: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", "", s or ""))).strip()


def commons_fetch(query: str, used: set):
    """Return (PIL.Image, credit_str) for a real photo, or None."""
    try:
        r = SESSION.get(API, params={
            "action": "query", "generator": "search", "gsrsearch": f"{query} filetype:bitmap",
            "gsrnamespace": 6, "gsrlimit": 14, "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata", "iiurlwidth": 2400,
            "iiextmetadatafilter": "Artist|LicenseShortName", "format": "json"}, timeout=25)
        pages = list(((r.json().get("query") or {}).get("pages") or {}).values())
    except Exception as e:
        log("  commons search failed:", e)
        return None
    pages.sort(key=lambda p: p.get("index", 99))
    head = pages[:5]
    random.shuffle(head)
    pages = head + pages[5:]
    for p in pages:
        title = p.get("title", "")
        info = (p.get("imageinfo") or [{}])[0]
        if title in used or BAD_TITLE.search(title):
            continue
        if (info.get("mime") or "").lower() != "image/jpeg":
            continue
        w, h = int(info.get("width") or 0), int(info.get("height") or 0)
        if w < 1000 or h < 700 or w / max(h, 1) > 3.0 or h / max(w, 1) > 2.5:
            continue
        url = info.get("thumburl") or info.get("url")
        try:
            resp = SESSION.get(url, timeout=40)
            if not resp.ok or len(resp.content) < 20_000:
                continue
            import io
            img = Image.open(io.BytesIO(resp.content))
            img = ImageOps.exif_transpose(img).convert("RGB")
            if img.width < 900:
                continue
        except Exception as e:
            log("  download failed:", e)
            continue
        used.add(title)
        meta = info.get("extmetadata") or {}
        artist = _strip((meta.get("Artist") or {}).get("value", ""))[:50] or "Unknown"
        lic = _strip((meta.get("LicenseShortName") or {}).get("value", "")) or "free licence"
        log(f"  photo: {title[:70]}")
        return img, f"{artist} ({lic})"
    return None


def get_photo(queries, used):
    for q in list(queries) + random.sample(GENERIC_QUERIES, 3):
        got = commons_fetch(q, used)
        if got:
            return got
    return None


def make_dial(seed: int) -> Image.Image:
    """Procedural vintage dial: guaranteed fallback so a render can never fail for lack of a photo."""
    rnd = random.Random(seed)
    S = 2000
    img = Image.new("RGB", (S, S), (20, 17, 14))
    d = ImageDraw.Draw(img)
    c = S // 2
    for r in range(900, 0, -6):  # warm radial glow
        k = r / 900
        col = (int(34 + 26 * (1 - k)), int(28 + 20 * (1 - k)), int(22 + 12 * (1 - k)))
        d.ellipse((c - r, c - r, c + r, c + r), fill=col)
    d.ellipse((c - 820, c - 820, c + 820, c + 820), outline=GOLD, width=10)
    d.ellipse((c - 780, c - 780, c + 780, c + 780), outline=(120, 98, 58), width=3)
    for i in range(60):
        a = math.radians(i * 6)
        big = i % 5 == 0
        r0, r1 = (640 if big else 720), 760
        d.line((c + r0 * math.sin(a), c - r0 * math.cos(a), c + r1 * math.sin(a), c - r1 * math.cos(a)),
               fill=GOLD if big else (150, 128, 84), width=16 if big else 5)
    for ang, ln, wd in ((rnd.choice([300, 305, 310]), 430, 26), (60, 620, 16)):
        a = math.radians(ang)
        d.line((c, c, c + ln * math.sin(a), c - ln * math.cos(a)), fill=CREAM, width=wd)
    d.ellipse((c - 34, c - 34, c + 34, c + 34), fill=GOLD)
    return img


# ----------------------------------------------------------------------------- grading / shots
def ease(p: float) -> float:
    p = min(1.0, max(0.0, p))
    return p * p * (3 - 2 * p)


def grade(img: Image.Image) -> Image.Image:
    a = np.asarray(img, dtype=np.float32) / 255.0
    a = (a - 0.5) * 1.10 + 0.5
    gray = a.mean(axis=2, keepdims=True)
    a = gray + (a - gray) * 0.90                         # slight desaturation
    a[..., 0] *= 1.06
    a[..., 1] *= 1.01
    a[..., 2] *= 0.86                                    # warm vintage cast
    a = a * 0.95 + 0.035                                 # lifted blacks
    return Image.fromarray((np.clip(a, 0, 1) * 255).astype(np.uint8))


class Shot:
    def __init__(self, img: Image.Image, rnd: random.Random):
        img = grade(img)
        s0 = max(W / img.width, H / img.height) * KB
        self.base = img.resize((round(img.width * s0), round(img.height * s0)), Image.LANCZOS)
        self.bw, self.bh = self.base.size
        self.z0, self.z1 = rnd.choice([(1.0, 1.16), (1.16, 1.0), (1.0, 1.12)])
        self.fx0, self.fx1 = rnd.choice([(0.12, 0.88), (0.88, 0.12), (0.2, 0.8), (0.8, 0.2)])
        self.fy0, self.fy1 = rnd.choice([(0.35, 0.65), (0.65, 0.35), (0.5, 0.5)])
        self.t0 = self.t1 = 0.0

    def frame(self, t: float) -> Image.Image:
        e = ease((t - self.t0) / max(self.t1 - self.t0, 1e-3))
        z = self.z0 + (self.z1 - self.z0) * e
        cw, ch = W * KB / z, H * KB / z
        cw, ch = min(cw, self.bw), min(ch, self.bh)
        x0 = (self.bw - cw) * (self.fx0 + (self.fx1 - self.fx0) * e)
        y0 = (self.bh - ch) * (self.fy0 + (self.fy1 - self.fy0) * e)
        return self.base.resize((W, H), Image.BICUBIC, box=(x0, y0, x0 + cw, y0 + ch))


def build_vignette() -> np.ndarray:
    ys, xs = np.mgrid[0:H, 0:W].astype(np.float32)
    d = np.sqrt(((xs - W / 2) / (W / 2)) ** 2 + ((ys - H / 2) / (H / 2)) ** 2) / 1.414
    v = 1.0 - 0.50 * np.clip(d, 0, 1) ** 2.0
    bottom = np.clip((ys - 950) / 750, 0, 1) ** 1.4 * 0.50     # darken under captions for legibility
    top = np.clip((380 - ys) / 380, 0, 1) ** 1.4 * 0.38        # darken under brand tag
    return (v * (1 - bottom) * (1 - top))[..., None].astype(np.float32)


# ----------------------------------------------------------------------------- text overlays
def text_w(draw, s, font, stroke=0):
    b = draw.textbbox((0, 0), s, font=font, stroke_width=stroke)
    return b[2] - b[0]


def wrap_lines(draw, words, font, max_w, stroke=0):
    lines, cur = [], []
    for w in words:
        test = " ".join(cur + [w])
        if cur and text_w(draw, test, font, stroke) > max_w:
            lines.append(cur)
            cur = [w]
        else:
            cur.append(w)
    if cur:
        lines.append(cur)
    return lines


def spaced(draw, xy_center, s, font, fill, spacing, stroke=0, stroke_fill=(0, 0, 0)):
    widths = [draw.textlength(ch, font=font) for ch in s]
    total = sum(widths) + spacing * (len(s) - 1)
    x = xy_center[0] - total / 2
    for ch, wd in zip(s, widths):
        draw.text((x, xy_center[1]), ch, font=font, fill=fill, stroke_width=stroke, stroke_fill=stroke_fill)
        x += wd + spacing


def render_caption(words, active: int, font) -> Image.Image:
    """words: list[str] (already upper-cased). Highlight words[active] in gold. Returns tight RGBA tile."""
    probe = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    stroke = 7
    lines = wrap_lines(probe, words, font, 930, stroke)
    lh = int(font.size * 1.18)
    tile = Image.new("RGBA", (W, lh * len(lines) + 40), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    idx = 0
    for li, line in enumerate(lines):
        full = " ".join(line)
        x = (W - text_w(d, full, font, stroke)) / 2
        for wi, word in enumerate(line):
            col = GOLD if idx == active else CREAM
            d.text((x, 20 + li * lh), word, font=font, fill=col, stroke_width=stroke, stroke_fill=(12, 9, 6))
            x += d.textlength(word + " ", font=font)
            idx += 1
    return tile


def make_tag(ep: int) -> Image.Image:
    tile = Image.new("RGBA", (W, 190), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    spaced(d, (W / 2, 28), "THE CHRONO ARCHIVE", find_font("serif", 40), GOLD, 7, 3)
    d.line((W / 2 - 90, 100, W / 2 + 90, 100), fill=GOLD, width=3)
    spaced(d, (W / 2, 118), f"EPISODE {ep:02d}", find_font("sans", 28), CREAM, 8, 2)
    return tile


def make_title(title: str, ep: int) -> Image.Image:
    tile = Image.new("RGBA", (W, 620), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    font = find_font("serif", 118)
    lines = wrap_lines(d, title.upper().split(), font, 900, 6)
    lh = 140
    y = (620 - lh * len(lines)) // 2 - 20
    for line in lines:
        s = " ".join(line)
        d.text(((W - text_w(d, s, font, 6)) / 2, y), s, font=font, fill=CREAM, stroke_width=6, stroke_fill=(12, 9, 6))
        y += lh
    d.line((W / 2 - 120, y + 18, W / 2 + 120, y + 18), fill=GOLD, width=6)
    return tile


def make_outro(ep: int) -> Image.Image:
    tile = Image.new("RGBA", (W, 130), (0, 0, 0, 0))
    d = ImageDraw.Draw(tile)
    spaced(d, (W / 2, 20), f"FOLLOW FOR EPISODE {ep + 1:02d}", find_font("sans", 44), GOLD, 5, 4)
    return tile


def with_alpha(tile: Image.Image, a: float) -> Image.Image:
    if a >= 0.999:
        return tile
    t = tile.copy()
    t.putalpha(t.getchannel("A").point(lambda v: int(v * a)))
    return t


# ----------------------------------------------------------------------------- audio
async def _tts_once(text: str, voice: str, mp3: Path):
    import edge_tts
    try:
        comm = edge_tts.Communicate(text, voice, rate=RATE, boundary="WordBoundary")
    except TypeError:                       # older edge-tts: word boundaries are the default
        comm = edge_tts.Communicate(text, voice, rate=RATE)
    marks, got = [], 0
    with open(mp3, "wb") as f:
        async for ch in comm.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
                got += len(ch["data"])
            elif ch["type"] == "WordBoundary":
                marks.append((ch["offset"] / 1e7, (ch["offset"] + ch["duration"]) / 1e7))
    if got < 2000:
        raise RuntimeError("empty audio")
    return marks


_voice_ok = None


def tts_scene(text: str, mp3: Path):
    global _voice_ok
    voices = [_voice_ok] if _voice_ok else [VOICE] + [v for v in VOICE_FALLBACKS if v != VOICE]
    last = None
    for v in voices:
        for attempt in range(3):
            try:
                marks = asyncio.run(_tts_once(text, v, mp3))
                _voice_ok = v
                return marks
            except Exception as e:
                last = e
                log(f"  tts {v} attempt {attempt + 1} failed: {e}")
                time.sleep(2 + attempt * 2)
    raise RuntimeError(f"TTS failed: {last}")


def mp3_to_wav(mp3: Path, wav: Path):
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(mp3), "-ac", "1", "-ar", "44100",
                    "-sample_fmt", "s16", str(wav)], check=True, timeout=90)


def read_wav(path: Path):
    with wave.open(str(path), "rb") as w:
        return w.readframes(w.getnframes()), w.getframerate()


def write_wav(path: Path, data: bytes, rate: int):
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(data)


def align_words(script_words, marks, dur):
    """Give each script word a (start, end). Use TTS word marks when counts match, else spread by characters."""
    n = len(script_words)
    if marks and len(marks) == n:
        return [(a, b) for a, b in marks]
    lo = marks[0][0] if marks else 0.0
    hi = marks[-1][1] if marks else dur
    weights = [max(2, len(re.sub(r"\W", "", w))) for w in script_words]
    tot, t, out = float(sum(weights)), lo, []
    for wgt in weights:
        seg = (hi - lo) * wgt / tot
        out.append((t, t + seg))
        t += seg
    return out


def make_bed(duration: float, rate: int = 44100) -> np.ndarray:
    """Quiet original sound bed: 8 beats/sec mechanical tick-tock over a soft low drone. No copyrighted music."""
    n = int((duration + 1) * rate)
    t = np.arange(n, dtype=np.float32) / rate
    bed = np.zeros(n, dtype=np.float32)
    for f, g in ((110.0, 0.030), (164.81, 0.020), (220.0, 0.014), (329.63, 0.006)):
        bed += g * np.sin(2 * np.pi * f * t) * (0.8 + 0.2 * np.sin(2 * np.pi * 0.07 * t + f))
    beat = int(rate / 8)
    burst = int(0.012 * rate)
    bt = np.arange(burst, dtype=np.float32) / rate
    for k, pos in enumerate(range(0, n - burst, beat)):
        freq = 2300.0 if k % 2 == 0 else 1750.0
        click = np.sin(2 * np.pi * freq * bt) * np.exp(-bt / 0.0022)
        bed[pos:pos + burst] += click * (0.20 if k % 2 == 0 else 0.15)
    bed *= np.clip(t / 1.0, 0, 1) * np.clip((duration - t) / 1.0 + 1, 0, 1)
    return bed


# ----------------------------------------------------------------------------- render
def render_reel(ep_data: dict, ep: int, out: Path, workdir: Path) -> int:
    scenes = ep_data["scenes"][:4]
    rnd = random.Random(ep * 7919 + 13)

    # 1) voice + timings
    log("voice ...")
    voice_pcm, rate = b"", 44100
    scene_info = []   # (start, dur, words_text, (start,end) list)
    cursor = 0.0
    for i, sc in enumerate(scenes):
        mp3, wav = workdir / f"s{i}.mp3", workdir / f"s{i}.wav"
        marks = tts_scene(sc["say"], mp3)
        mp3_to_wav(mp3, wav)
        pcm, rate = read_wav(wav)
        dur = len(pcm) / 2 / rate
        gap = GAP + (0.9 if i == len(scenes) - 1 else 0.0)
        voice_pcm += pcm + b"\x00\x00" * int(rate * gap)
        script_words = sc["say"].split()
        spans = align_words(script_words, marks, dur)
        scene_info.append((cursor, dur + gap, script_words, spans))
        cursor += dur + gap
    total = cursor
    write_wav(workdir / "voice.wav", voice_pcm, rate)
    bed = make_bed(total, rate)
    write_wav(workdir / "bed.wav", (np.clip(bed, -1, 1) * 32767).astype(np.int16).tobytes(), rate)
    log(f"narration {total:.1f}s")

    # 2) photos -> shots (two per scene)
    log("photos ...")
    used, credits, real = set(), [], 0
    shots = []
    for i, sc in enumerate(scenes):
        qs = (sc["q"] + GENERIC_QUERIES)[:2]
        start, dur = scene_info[i][0], scene_info[i][1]
        for j in range(2):
            got = get_photo([qs[j]], used)
            if got:
                img, credit = got
                credits.append(credit)
                real += 1
            else:
                img = make_dial(ep * 10 + i * 2 + j)
            shot = Shot(img, rnd)
            shot.t0 = start + j * dur / 2
            shots.append(shot)
    for k, s in enumerate(shots):
        s.t1 = (shots[k + 1].t0 + XF) if k + 1 < len(shots) else total
    log(f"real photos: {real}/{len(shots)}")
    if real < MIN_REAL_PHOTOS and not DRY_RUN:
        raise RuntimeError(f"Only {real} real photos found (need {MIN_REAL_PHOTOS}); not posting a weak Reel.")

    # 3) captions: chunks of up to 3 words
    cap_font = find_font("sans", 86)
    chunks = []   # dict(words=[display], starts=[...], t0, t1)
    for (_, _, sw, spans) in scene_info:
        cur = None
        for w, (a, b) in zip(sw, spans):
            disp = re.sub(r"[,.;:]+$", "", w).upper()
            if cur is None:
                cur = {"words": [], "starts": [], "ends": []}
            cur["words"].append(disp)
            cur["starts"].append(a + scene_info[[x[2] for x in scene_info].index(sw)][0])
            cur["ends"].append(b + scene_info[[x[2] for x in scene_info].index(sw)][0])
            end_punct = bool(re.search(r"[.,;:!?]$", w))
            if len(cur["words"]) >= 3 or end_punct or sum(len(x) for x in cur["words"]) > 18:
                chunks.append(cur)
                cur = None
        if cur:
            chunks.append(cur)
    for k, c in enumerate(chunks):
        c["t0"] = c["starts"][0]
        nxt = chunks[k + 1]["starts"][0] if k + 1 < len(chunks) else total
        c["t1"] = min(nxt, c["ends"][-1] + 0.25) if nxt - c["ends"][-1] < 0.6 else c["ends"][-1] + 0.2
    cap_cache = {}

    tag = make_tag(ep)
    title = make_title(ep_data["title"], ep)
    outro = make_outro(ep)
    vig = build_vignette()
    grain = [(np.random.RandomState(s).randn(H, W, 1).astype(np.float32) * 4.0) for s in range(4)]

    # 4) encode: raw frames -> ffmpeg (video + mixed audio in one pass)
    n_frames = int(round(total * FPS))
    cmd = ["ffmpeg", "-y", "-loglevel", "error",
           "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS), "-i", "-",
           "-i", str(workdir / "voice.wav"), "-i", str(workdir / "bed.wav"),
           "-filter_complex",
           "[2:a]volume=0.55[b];[1:a][b]amix=inputs=2:duration=first:dropout_transition=0,volume=2,"
           "loudnorm=I=-14:TP=-1.5:LRA=11,aresample=44100[a]",
           "-map", "0:v", "-map", "[a]",
           "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
           "-profile:v", "high", "-level", "4.1", "-g", "60", "-movflags", "+faststart",
           "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-shortest", str(out)]
    errlog = workdir / "ffmpeg.err"
    log(f"encoding {n_frames} frames ...")
    with open(errlog, "wb") as ef:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=ef)
        k = 0
        try:
            for fi in range(n_frames):
                t = fi / FPS
                while k + 1 < len(shots) and t >= shots[k + 1].t0:
                    k += 1
                img = shots[k].frame(t)
                if k > 0 and t - shots[k].t0 < XF:
                    a = ease((t - shots[k].t0) / XF)
                    img = Image.blend(shots[k - 1].frame(t), img, a)
                arr = np.asarray(img, dtype=np.float32) * vig + grain[fi % 4]
                frame = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8))

                frame.paste(tag, (0, 215), tag)
                if t < 2.9:                                     # title card = hook
                    a = 1.0 if t < 2.3 else max(0.0, (2.9 - t) / 0.6)
                    tt = with_alpha(title, a)
                    frame.paste(tt, (0, 430), tt)
                if t > total - 2.4:                             # follow CTA
                    a = min(1.0, (t - (total - 2.4)) / 0.4)
                    ot = with_alpha(outro, a)
                    frame.paste(ot, (0, 1390), ot)
                if t >= 1.0 or t >= 0:                          # captions
                    for c in chunks:
                        if c["t0"] <= t < c["t1"]:
                            act = max(i for i, s in enumerate(c["starts"]) if s <= t) if t >= c["starts"][0] else 0
                            key = (id(c), act)
                            if key not in cap_cache:
                                cap_cache[key] = render_caption(c["words"], act, cap_font)
                            tile = cap_cache[key]
                            if t < 2.9 and c is chunks[0]:
                                pass
                            frame.paste(tile, (0, 1080), tile)
                            break
                proc.stdin.write(frame.tobytes())
        except BrokenPipeError:
            pass
        finally:
            try:
                proc.stdin.close()
            except Exception:
                pass
        rc = proc.wait(timeout=600)
    if rc != 0 or not out.exists() or out.stat().st_size < 100_000:
        raise RuntimeError("ffmpeg failed: " + errlog.read_bytes().decode(errors="replace")[-1500:])
    log(f"rendered {out} ({out.stat().st_size / 1e6:.1f} MB)")
    ep_data["_credits"] = credits
    return real


# ----------------------------------------------------------------------------- instagram
def ig_base() -> str:
    host = "https://graph.instagram.com" if IG_TOKEN.startswith("IG") else "https://graph.facebook.com"
    return f"{host}/v24.0"


def ig_media_count() -> int:
    url, params, n = f"{ig_base()}/{IG_USER_ID}/media", {"fields": "id", "limit": 100, "access_token": IG_TOKEN}, 0
    for _ in range(25):
        j = requests.get(url, params=params, timeout=30).json()
        if "data" not in j:
            raise RuntimeError(j)
        n += len(j["data"])
        nxt = (j.get("paging") or {}).get("next")
        if not nxt:
            break
        url, params = nxt, None
    return n


def post_ig(mp4: Path, caption: str) -> None:
    base = ig_base()
    c = requests.post(f"{base}/{IG_USER_ID}/media",
                      data={"media_type": "REELS", "upload_type": "resumable", "caption": caption,
                            "share_to_feed": "true", "access_token": IG_TOKEN}, timeout=60).json()
    if "id" not in c or "uri" not in c:
        raise RuntimeError(f"IG create container failed: {c}")
    cid, uri = c["id"], c["uri"]
    with open(mp4, "rb") as f:
        up = requests.post(uri, headers={"Authorization": f"OAuth {IG_TOKEN}", "offset": "0",
                                         "file_size": str(mp4.stat().st_size),
                                         "Content-Type": "application/octet-stream"}, data=f, timeout=300)
    if not up.ok:
        raise RuntimeError(f"IG upload failed: {up.status_code} {up.text[:300]}")
    for _ in range(45):
        st = requests.get(f"{base}/{cid}", params={"fields": "status_code,status", "access_token": IG_TOKEN},
                          timeout=30).json()
        code = st.get("status_code")
        if code == "FINISHED":
            break
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"IG processing error: {st}")
        time.sleep(8)
    else:
        raise RuntimeError("IG processing timed out")
    for attempt in range(4):
        r = requests.post(f"{base}/{IG_USER_ID}/media_publish",
                          data={"creation_id": cid, "access_token": IG_TOKEN}, timeout=90)
        if r.ok:
            return
        log("publish attempt failed:", r.text[:300])
        time.sleep(10)
    raise RuntimeError("IG publish failed")


# ----------------------------------------------------------------------------- main
def build_caption(ep_data: dict, ep: int) -> str:
    hook = ep_data["scenes"][0]["say"].split(". ")[0].rstrip(".") + "."
    creds = []
    for c in ep_data.get("_credits", []):
        if c not in creds:
            creds.append(c)
    credit_line = "Photos via Wikimedia Commons: " + "; ".join(creds[:6]) if creds else "Photos via Wikimedia Commons."
    cap = (f"{ep_data['title']} | Episode {ep:02d}\n\n{hook}\n\n"
           f"Follow {HANDLE} for the next chapter of watch history.\n\n{ep_data['tags']}\n\n{credit_line}")
    return cap[:2150]


def main() -> None:
    ep = 1 + EP_BASE + EP_OFFSET
    if IG_USER_ID and IG_TOKEN:
        try:
            ep = ig_media_count() + 1 + EP_BASE + EP_OFFSET
        except Exception as e:
            log("could not read media count, using fallback numbering:", e)
            ep = int(os.getenv("GITHUB_RUN_NUMBER", "1")) + EP_BASE + EP_OFFSET
    topic = os.getenv("TOPIC", "").strip()
    if topic:
        match = [e for e in EPISODES if topic.lower() in e["title"].lower()]
        ep_data = dict(match[0]) if match else custom_episode(topic)
    else:
        ep_data = dict(EPISODES[(ep - 1) % len(EPISODES)])
    log(f"Episode {ep}: {ep_data['title']}")

    OUT_MP4.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as td:
        render_reel(ep_data, ep, OUT_MP4, Path(td))

    if DRY_RUN:
        log("DRY RUN - not posting.")
        return
    post_ig(OUT_MP4, build_caption(ep_data, ep))
    log("POSTED:", ep_data["title"], f"(episode {ep})")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        log("FAILED:", repr(e))
        sys.exit(1)
