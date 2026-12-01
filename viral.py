"""viral.py - drop-in upgrade for bot.py (THE CHRONO ARCHIVE).

Install: put this file next to bot.py and add ONE line directly above
`if __name__ == "__main__":` at the bottom of bot.py:

    import viral; viral.install(globals())

What it changes (everything else in bot.py stays as is):
  1. Viral script: curiosity-gap hook, surprising fact, twist, proof,
     payoff + debate question that loops back to the hook.
  2. Big on-screen hook text for the first ~2.5 seconds.
  3. Caption with hook, question, follow line, source and hashtags.
  4. White-background product shots become clean cutouts on a studio
     backdrop (no more white bars).
  5. A photo used twice in one reel is punched in on a different detail,
     so it never looks like the same slide again.
  6. Picks stories more likely to travel (big brands, prices, records).
  7. Slightly faster voice.
"""

import os
import re
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageOps

W, H = 1080, 1920

S = {"hook": "", "ass_n": 0, "seen": {}}

BRAND_TAGS = {
    "Rolex": "#rolex", "Omega": "#omega", "Patek Philippe": "#patekphilippe",
    "Audemars Piguet": "#audemarspiguet", "Tudor": "#tudor",
    "Seiko": "#seiko", "Grand Seiko": "#grandseiko", "Cartier": "#cartier",
    "Breitling": "#breitling", "IWC": "#iwc", "Jaeger-LeCoultre": "#jlc",
    "Vacheron Constantin": "#vacheronconstantin", "Longines": "#longines",
    "TAG Heuer": "#tagheuer", "Heuer": "#heuer", "Zenith": "#zenith",
    "Panerai": "#panerai", "Hamilton": "#hamilton", "Casio": "#gshock",
    "Richard Mille": "#richardmille", "Hublot": "#hublot",
    "Blancpain": "#blancpain", "Breguet": "#breguet",
}

CORE_TAGS = [
    "#watches", "#watchesofinstagram", "#watchcollector", "#horology",
    "#watchnerd", "#wruw", "#watchfam", "#watchreels", "#chronoarchive",
]

VIRAL_TERMS = {
    "rolex": 3, "patek": 3, "audemars": 3, "royal oak": 2, "nautilus": 2,
    "omega": 2, "speedmaster": 2, "moonwatch": 2, "submariner": 2,
    "daytona": 2, "tudor": 1, "seiko": 1, "casio": 1, "swatch": 2,
    "million": 3, "record": 3, "auction": 2, "sold": 2, "price": 2,
    "$": 2, "discontinued": 3, "rare": 2, "vintage": 1, "first": 1,
    "launch": 1, "new": 1, "vs": 2, "worth": 2, "secret": 2, "never": 1,
    "limited": 2, "steal": 2, "iconic": 1,
}


# ------------------------------------------------------------------
# helpers
# ------------------------------------------------------------------

def _hashtags(research):
    tags = []
    brands = [research.get("brand", "")] + [
        w.get("brand", "") for w in (research.get("other_watches") or [])[:2]
    ]
    for b in brands:
        t = BRAND_TAGS.get(str(b).strip())
        if t and t not in tags:
            tags.append(t)
    return (tags[:2] + CORE_TAGS)[:11]


def _viral_bonus(candidate):
    blob = (
        f"{candidate.get('title', '')} {candidate.get('summary', '')}"
    ).lower()
    return sum(w for term, w in VIRAL_TERMS.items() if term in blob)


def _fp(img):
    return bytes(p // 32 for p in img.convert("L").resize((8, 8)).tobytes())


_REGIONS = [
    (0.5, 0.5, 1.7), (0.5, 0.35, 2.0), (0.62, 0.6, 1.9), (0.4, 0.45, 2.3),
]


def _punch(img, n):
    cx, cy, z = _REGIONS[n % len(_REGIONS)]
    w, h = img.size
    cw, ch = int(w / z), int(h / z)
    if cw < 640:
        cw = min(w, 640)
        ch = int(cw * h / w)
    x = int(min(max(cx * w - cw / 2, 0), w - cw))
    y = int(min(max(cy * h - ch / 2, 0), h - ch))
    return img.crop((x, y, x + cw, y + ch))


def _bg_mask(img):
    """255 = subject, 0 = white studio background (flood-filled from edges,
    so white sub-dials inside the watch are preserved)."""
    w, h = img.size
    bw = img.convert("L").point(lambda p: 255 if p > 238 else 0)
    seeds = [
        (0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1),
        (w // 2, 0), (w // 2, h - 1), (0, h // 2), (w - 1, h // 2),
    ]
    for s in seeds:
        if bw.getpixel(s) == 255:
            ImageDraw.floodfill(bw, s, 128)
    bg = bw.point(lambda p: 255 if p == 128 else 0)
    return ImageOps.invert(bg).filter(ImageFilter.GaussianBlur(1.2))


def _studio_backdrop():
    top, bot = (34, 27, 22), (9, 10, 13)
    g = Image.linear_gradient("L").resize((W, H))
    canvas = Image.composite(
        Image.new("RGB", (W, H), bot), Image.new("RGB", (W, H), top), g
    )
    glow = ImageOps.invert(Image.radial_gradient("L")).resize((W, H))
    glow = glow.point(lambda p: int(p * 0.55))
    return Image.composite(Image.new("RGB", (W, H), (120, 88, 50)), canvas, glow)


def _finish(canvas, output):
    g = Image.linear_gradient("L").resize((W, 780)).point(
        lambda p: int(185 * (p / 255) ** 1.65)
    )
    canvas.paste(Image.new("RGB", (W, 780), (6, 8, 12)), (0, H - 780), g)
    canvas.save(output, "JPEG", quality=95)


def _compose_cutout(src, mask):
    bbox = mask.point(lambda p: 255 if p > 40 else 0).getbbox()
    if bbox:
        src, mask = src.crop(bbox), mask.crop(bbox)
    canvas = _studio_backdrop()
    scale = min(W * 0.86 / src.width, 1100 / src.height)
    size = (max(1, int(src.width * scale)), max(1, int(src.height * scale)))
    subj = src.resize(size, Image.Resampling.LANCZOS)
    m = mask.resize(size, Image.Resampling.LANCZOS)
    x = (W - size[0]) // 2
    y = max(230, int(H * 0.40 - size[1] / 2))
    shadow = Image.new("L", (W, H), 0)
    shadow.paste(m.point(lambda p: int(p * 0.55)), (x, y + 30))
    shadow = shadow.filter(ImageFilter.GaussianBlur(40))
    canvas.paste(Image.new("RGB", (W, H), (0, 0, 0)), (0, 0), shadow)
    canvas.paste(subj, (x, y), m)
    return canvas


# ------------------------------------------------------------------
# viral script
# ------------------------------------------------------------------

def _viral_script(ns, article, research, topic_query):
    import json
    clean_text = ns["clean_text"]
    limit_scene = ns["limit_scene"]
    sanitize = ns["sanitize_human_words"]
    is_bad = ns["is_boilerplate_or_ad_text"]
    build_q = ns["build_scene_query"]

    focus = f"Extra focus requested: {topic_query}\n" if topic_query else ""
    prompt = f"""
You write viral Instagram Reels scripts for a watch page called THE CHRONO ARCHIVE.
Goal: maximum watch-time, shares, saves and comments. {focus}
Use ONLY facts found in the article. Never invent numbers, references or history.
Sound like a sharp watch friend talking out loud: contractions, short sentences,
one idea per scene. No ads, no marketing copy.
BANNED words: timepiece, horological, masterpiece, delve, testament, elevate,
stunning, boasts, unveils, craftsmanship, iconic, legendary.

EXACTLY 5 scenes:
1 HOOK (max 9 words): a surprising claim, tension or question that opens a
  curiosity gap. Do not start with "This", "Today" or just the brand name.
  Energy examples: "Nobody expected this watch to cost that much."
  "This chronograph went to space. Look at it now."
2 STORY (12-17 words): the most surprising concrete fact in the article
  (a number, date, price, person).
3 TWIST (12-17 words): the detail most people miss. Start with "But" or
  "Here's the part".
4 PROOF (12-17 words): one more specific detail that makes people want it
  or argue about it.
5 PAYOFF + DEBATE (max 18 words): close the loop by echoing the hook, then
  ask a split-opinion question such as "Would you wear it, or pass?"

Also return:
- hook_text: max 6 words, shown big on screen in the first 2 seconds.
- caption_body: two short lines, the last line is a question.
- per scene: view (front, back, detail, wrist, people, workshop, historical,
  environment), photo_hint (a literal photo of what is said), image_search
  (exact brand/model/reference).

ARTICLE RESEARCH:
{json.dumps(research, ensure_ascii=False)}

ARTICLE TITLE: {article['title']}
ARTICLE TEXT:
{article['text']}

Return ONLY JSON:
{{"title":"","hook_text":"","caption_body":"",
"scenes":[{{"voice":"","view":"detail","photo_hint":"","image_search":""}}]}}
"""
    data = ns["gemini_json"](prompt, temperature=0.7, timeout=30)
    if not data or not isinstance(data.get("scenes"), list) \
            or len(data["scenes"]) != 5:
        return None

    valid = {"front", "back", "detail", "wrist", "people",
             "workshop", "historical", "environment"}
    for i, sc in enumerate(data["scenes"]):
        voice = limit_scene(sanitize(sc.get("voice", "")),
                            max_words=11 if i == 0 else 20)
        if not voice or is_bad(voice):
            return None
        sc["voice"] = voice
        sc["photo_hint"] = clean_text(sc.get("photo_hint", ""))
        sc["image_search"] = clean_text(sc.get("image_search", ""))
        view = clean_text(sc.get("view", "detail")).lower()
        sc["view"] = view if view in valid else "detail"
        if not sc["image_search"]:
            sc["image_search"] = build_q(article, research, sc)

    hook_voice = data["scenes"][0]["voice"]
    hook_text = clean_text(data.get("hook_text", "")).upper()
    if not hook_text or len(hook_text.split()) > 7:
        hook_text = " ".join(hook_voice.upper().split()[:6]).rstrip(".,!?")
    data["hook_text"] = hook_text
    data["title"] = clean_text(data.get("title")) or article["title"]

    body = clean_text(data.get("caption_body", ""))
    src = article.get("source", "")
    data["caption"] = (
        f"{hook_voice}\n\n{body}\n\n"
        "Follow @chrono_archivist for a new watch story every day.\n\n"
        f"Source: {src}\n\n{' '.join(_hashtags(research))}"
    )[:2200]
    return data


# ------------------------------------------------------------------
# install
# ------------------------------------------------------------------

def install(ns):
    orig_gen = ns["generate_script"]
    orig_compose = ns["compose_photo"]
    orig_choose = ns["choose_article"]
    orig_ass = ns["write_ass"]

    def generate_script(article, research, topic_query="",
                        voice_style="viral"):
        if (voice_style or "").lower() != "viral":
            return orig_gen(article, research, topic_query, voice_style)
        S["seen"], S["ass_n"], S["hook"] = {}, 0, ""
        data = _viral_script(ns, article, research, topic_query)
        if data:
            S["hook"] = data.get("hook_text", "")
            return data
        return orig_gen(article, research, topic_query, "human")

    def compose_photo(source, output, variant=0):
        src = ImageOps.exif_transpose(source).convert("RGB")
        fp = _fp(src)
        n = S["seen"].get(fp, 0)
        S["seen"][fp] = n + 1
        if n:
            src = _punch(src, n)
        small = src.copy()
        small.thumbnail((1000, 1000), Image.Resampling.LANCZOS)
        mask = _bg_mask(small)
        bg_frac = mask.histogram()[0] / float(small.width * small.height)
        if bg_frac > 0.22:
            _finish(_compose_cutout(small, mask), output)
        else:
            orig_compose(src, output, variant)

    def choose_article(candidates, picked_urls, topic_query=""):
        if not topic_query and len(candidates) > 6:
            ranked = sorted(candidates, key=_viral_bonus, reverse=True)
            pool = ranked[:max(12, len(ranked) // 2)]
            try:
                return orig_choose(pool, picked_urls, topic_query)
            except RuntimeError:
                pass
        return orig_choose(candidates, picked_urls, topic_query)

    def write_ass(text, duration, output, cues=None):
        orig_ass(text, duration, output, cues=cues)
        S["ass_n"] += 1
        if S["ass_n"] != 1 or not S["hook"]:
            return
        path = Path(output)
        s = path.read_text(encoding="utf-8")
        style = (
            "Style: Hook,DejaVu Sans,88,&H0050C8FF,&H0000FFFF,&H000B0D12,"
            "&H96000000,1,0,0,0,100,100,0,0,1,6,3,8,70,70,260,1"
        )
        s = s.replace("\n[Events]", style + "\n\n[Events]", 1)
        lines = textwrap.wrap(S["hook"], 14)[:3]
        end = ns["ass_time"](min(2.6, float(duration)))
        s += (
            f"Dialogue: 1,{ns['ass_time'](0)},{end},Hook,,0,0,0,,"
            "{\\fad(120,220)\\fscx80\\fscy80\\t(0,220,\\fscx100\\fscy100)}"
            + "\\N".join(lines) + "\n"
        )
        path.write_text(s, encoding="utf-8")

    orig_tts = ns["tts_mp3"]

    def tts_mp3(text, output, timings_out=None, voice_style="standard"):
        # meme voice: normal-speed TTS (accurate subtitle cues) + gentle
        # pitch-up, with cues rescaled by the real duration change
        if (voice_style or "").lower() != "meme":
            return orig_tts(text, output, timings_out=timings_out,
                            voice_style=voice_style)
        orig_tts(text, output, timings_out=timings_out, voice_style="human")
        before = ns["audio_duration"](output)
        raw = output.with_name("raw_" + output.name)
        output.replace(raw)
        try:
            ns["run"](["ffmpeg", "-y", "-i", raw, "-af",
                       "asetrate=44100*1.06,aresample=44100,atempo=1.02",
                       "-c:a", "libmp3lame", "-b:a", "128k", output],
                      timeout=60)
            raw.unlink(missing_ok=True)
        except Exception:
            raw.replace(output)
            return
        after = ns["audio_duration"](output)
        f = after / before if before > 0 else 1.0
        if timings_out is not None:
            timings_out[:] = [(a * f, b * f, t) for a, b, t in timings_out]

    ns["tts_mp3"] = tts_mp3
    ns["generate_script"] = generate_script
    ns["compose_photo"] = compose_photo
    ns["choose_article"] = choose_article
    ns["write_ass"] = write_ass

    if os.getenv("VOICE_STYLE", "").strip().lower() in ("", "viral"):
        ns["VOICE_STYLE"] = "viral"
    ns["TTS_RATE"] = "+9%"
    # fewer vision-judge calls per scene = far fewer free-tier 429s
    ns["MAX_JUDGED_PER_SCENE"] = 5
